import os
from getpass import getpass
import time
import requests
import webbrowser
import logging
import json
from pathlib import Path


class VKUploader:
    def __init__(self, config):
        """Инициализация загрузчика ВК с конфигурацией"""
        self._token = ''
        self.vk_config = config['vk_settings']
        self.paths = config['paths']
        self.video_config = config['video_processing']
        self.setup_logging(config['logging'])
        self.create_directories()

        # Создаем OAuth URL
        self.oauth_url = (
            f'https://oauth.vk.com/authorize?client_id={self.vk_config["client_id"]}'
            f'&scope={self.vk_config["scopes"]}'
            f'&redirect_uri=https://oauth.vk.com/blank.html'
            f'&display=page&response_type=token&v={self.vk_config["api_version"]}'
        )

    def setup_logging(self, logging_config):
        """Настройка логирования"""
        log_file = Path(logging_config['file'])
        log_file.parent.mkdir(parents=True, exist_ok=True)

        # Создаем отдельный лог файл для ВК
        vk_log_file = log_file.parent / 'vk_upload.log'

        # Настраиваем логгер для ВК
        self.logger = logging.getLogger('vk_uploader')
        if not self.logger.handlers:
            formatter = logging.Formatter(logging_config['format'])

            # Файловый хендлер
            file_handler = logging.FileHandler(vk_log_file, encoding='utf-8')
            file_handler.setFormatter(formatter)

            # Консольный хендлер
            console_handler = logging.StreamHandler()
            console_handler.setFormatter(formatter)

            self.logger.addHandler(file_handler)
            self.logger.addHandler(console_handler)
            self.logger.setLevel(getattr(logging, logging_config['level']))

    def create_directories(self):
        """Создание необходимых директорий"""
        Path(self.paths['data_folder']).mkdir(parents=True, exist_ok=True)
        Path(self.paths['logs_folder']).mkdir(parents=True, exist_ok=True)

    def log(self, msg):
        """Логирование с выводом в консоль и файл"""
        if self._token:
            msg = str(msg).replace(self._token, '<TOKEN>')
        self.logger.info(msg)

    def save_token(self, token):
        """Сохранение токена в файл"""
        token_file = Path(self.paths['token_file'])
        with open(token_file, 'w', encoding='utf-8') as f:
            f.write(token)

    def get_saved_token(self):
        """Получение сохраненного токена"""
        token_file = Path(self.paths['token_file'])
        if token_file.exists():
            return token_file.read_text(encoding='utf-8').strip()
        return None

    def validate_token(self, token):
        """Проверка валидности токена"""
        try:
            resp = requests.post('https://api.vk.com/method/users.get', data={
                'access_token': token,
                'v': self.vk_config['api_version']
            }, timeout=20).json()
            return 'response' in resp
        except Exception as e:
            self.log(f'❌ Ошибка проверки токена: {e}')
            return False

    def get_access_token(self):
        """Получение токена доступа"""
        token = os.environ.get('VK_ACCESS_TOKEN') or self.get_saved_token()
        self._token = token or ''
        if token and self.validate_token(token):
            self.log('🔑 Используется сохранённый access_token')
            return token

        print('🌐 Открываю браузер для авторизации ВКонтакте...')
        webbrowser.open(self.oauth_url)
        token = getpass('🔐 Введите access_token: ').strip()
        self._token = token

        if self.validate_token(token):
            self.save_token(token)
            self.log('✅ Токен успешно сохранён.')
            return token
        else:
            self.log('❌ Неверный токен. Проверь, что вставил правильно.')
            raise ValueError("Неверный токен")

    def call_vk_api(self, method, params):
        """Вызов API ВКонтакте с повторными попытками"""
        url = f'https://api.vk.com/method/{method}'
        max_retries = self.vk_config['max_retries']
        delay = self.vk_config['retry_delay']

        for attempt in range(max_retries):
            try:
                resp = requests.post(url, data=params, timeout=30)
                if resp.status_code != 200:
                    self.log(f"❌ VK API status code: {resp.status_code}, текст: {resp.text}")
                    time.sleep(delay)
                    continue

                try:
                    data = resp.json()
                except Exception as ex:
                    self.log(f"❌ Не удалось распарсить JSON от VK: {ex} (raw: {resp.text})")
                    time.sleep(delay)
                    continue

                if 'error' in data and data['error'].get('error_code') == 6:
                    self.log(f"⏳ VK лимит: Too many requests, жду {delay} сек и пробую снова (попытка {attempt+1})...")
                    time.sleep(delay)
                    continue

                return data

            except Exception as e:
                self.log(f"❌ Exception VK API: {e}")
                time.sleep(delay)
                continue

        self.log("❌ call_vk_api: не удалось получить валидный ответ от VK")
        return {}

    def wait_for_video_publish(self, owner_id, video_id, token, timeout=600):
        """Ожидание публикации видео"""
        if int(owner_id) > 0:
            owner_id = f'-{owner_id}'
        else:
            owner_id = str(owner_id)

        start = time.time()
        while time.time() - start < timeout:
            try:
                resp = requests.post('https://api.vk.com/method/video.get', data={
                    'owner_id': owner_id,
                    'videos': f'{owner_id}_{video_id}',
                    'access_token': token,
                    'v': self.vk_config['api_version']
                }, timeout=20).json()

                if 'response' in resp and resp['response']['count'] > 0:
                    self.log(f"🎬 Видео опубликовано: https://vk.com/video{owner_id}_{video_id}")
                    return True

            except Exception as e:
                self.log(f"⚠️ Ошибка при проверке публикации: {e}")

            self.log("⏳ Видео ещё не опубликовано. Ожидание...")
            time.sleep(5)

        self.log("⚠️ Видео не появилось в течение timeout.")
        return False

    def load_titles(self):
        """Загрузка названий видео из файла"""
        # Используем абсолютный путь относительно текущего скрипта
        script_dir = Path(__file__).parent
        titles_file = script_dir / self.paths['titles_file']

        if not titles_file.exists():
            self.log(f'❌ Файл с названиями не найден: {titles_file}')
            return []

        with open(titles_file, 'r', encoding='utf-8') as f:
            titles = [line.strip() for line in f if line.strip()]

        self.log(f"📝 Загружено {len(titles)} названий из {titles_file}")
        return titles

    def load_description(self):
        """Загрузка описания из файла"""
        # Используем абсолютный путь относительно текущего скрипта
        script_dir = Path(__file__).parent
        desc_file = script_dir / self.paths['description_file']

        if not desc_file.exists():
            self.log(f'❌ Файл с описанием не найден: {desc_file}')
            return ""

        with open(desc_file, 'r', encoding='utf-8') as f:
            description = f.read().strip()

        self.log(f"📄 Загружено описание из {desc_file}")
        return description

    def get_sorted_video_files(self, video_dir):
        """Получение отсортированного списка видео файлов"""
        video_dir = Path(video_dir)
        if not video_dir.exists():
            self.log(f'❌ Папка с видео не найдена: {video_dir}')
            return []

        # Собираем все обработанные видео файлы
        files = [f for f in video_dir.iterdir() if f.name.startswith('short_') and f.suffix.lower() in ['.mp4', '.mov', '.mkv']]

        def extract_number(f):
            # Извлекаем номер из "short_Video 1.mp4"
            name = f.stem
            parts = name.split()
            for p in parts[::-1]:
                if p.isdigit():
                    return int(p)
            return 0

        files_sorted = sorted(files, key=extract_number)
        self.log(f"📁 Найдено {len(files_sorted)} обработанных видео файлов")
        return files_sorted

    def upload_video_to_group(self, video_path, token, group_id, title, description):
        """Загрузка видео в группу ВК"""
        self.log(f'📁 Загружаю видео: {video_path.name} в группу {group_id}')
        self.log(f'📄 Название: {title}')
        self.log(f'📝 Описание: {description[:100]}...' if len(description) > 100 else f'📝 Описание: {description}')

        params = {
            'group_id': group_id,
            'name': title,
            'description': description,
            'wallpost': 0,
            'access_token': token,
            'v': self.vk_config['api_version']
        }

        self.log('🔗 Получаю upload_url от VK...')
        data = self.call_vk_api('video.save', params)
        self.log('📝 Ответ video.save получен')

        if 'error' in data:
            self.log(f"❌ Ошибка video.save: {data['error']['error_msg']}")
            return None

        upload_url = data['response']['upload_url']
        owner_id = data['response']['owner_id']
        video_id = data['response']['video_id']

        self.log('☁️ Загружаю видео на VK сервер...')
        try:
            with open(video_path, 'rb') as f:
                files = {'video_file': (video_path.name, f)}
                upload_resp = requests.post(upload_url, files=files, timeout=1800)
        except Exception as e:
            self.log(f'❌ Исключение при загрузке видео: {e}')
            return None

        if upload_resp.status_code == 200:
            self.log('✅ Видео успешно загружено. Ждём публикации...')
            self.wait_for_video_publish(owner_id, video_id, token, timeout=600)
            video_url = f"https://vk.com/video-{group_id}_{video_id}"
            return video_url
        else:
            self.log(f'❌ Ошибка при загрузке видео: {upload_resp.status_code} {upload_resp.text}')
            return None

    def upload_all_videos(self):
        """Загрузка всех обработанных видео в группы ВК"""
        # Загружаем конфигурацию
        titles = self.load_titles()
        if not titles:
            self.log('❌ Нет названий для видео')
            return

        description = self.load_description()
        if not description:
            self.log('❌ Нет описания для видео')
            return

        # Получаем токен
        token = self.get_access_token()

        # Получаем видео файлы
        video_files = self.get_sorted_video_files(self.video_config['output_folder'])
        if not video_files:
            self.log(f'❌ Нет обработанных видео файлов в папке {self.video_config["output_folder"]}')
            return

        # Статистика
        total_uploads = 0
        successful_uploads = 0
        failed_uploads = 0

        # Результаты для сохранения
        results = []

        for idx, video_file in enumerate(video_files):
            if idx >= len(titles):
                self.log(f'⏭️ Видео {video_file.name} пропущено — не хватает названий в titles.txt')
                continue

            title = titles[idx]
            result_entry = [f"Видео: {video_file.name}", f"Название: {title}"]

            for group_id in self.vk_config['group_ids']:
                total_uploads += 1
                group_link = f"https://vk.com/public{group_id}"

                video_url = self.upload_video_to_group(video_file, token, group_id, title, description)

                if video_url:
                    successful_uploads += 1
                    result_entry.append(f"  ✅ Группа: {group_link}")
                    result_entry.append(f"     Видео: {video_url}")
                else:
                    failed_uploads += 1
                    result_entry.append(f"  ❌ Группа: {group_link}")
                    result_entry.append(f"     Ошибка загрузки")

                # Задержка между загрузками
                time.sleep(self.vk_config['upload_delay'])

            results.append('\n'.join(result_entry))

        # Сохраняем результаты
        results_file = Path(self.paths['logs_folder']) / 'upload_results.txt'
        with open(results_file, 'w', encoding='utf-8') as f:
            for result in results:
                f.write(result + '\n\n')

        # Итоговая статистика
        self.log(f"\n📊 СТАТИСТИКА ЗАГРУЗКИ:")
        self.log(f"📁 Обработано видео файлов: {len(video_files)}")
        self.log(f"🎯 Всего попыток загрузки: {total_uploads}")
        self.log(f"✅ Успешных загрузок: {successful_uploads}")
        self.log(f"❌ Неуспешных загрузок: {failed_uploads}")
        self.log(f"📄 Результаты сохранены в: {results_file}")

        return {
            'processed_videos': len(video_files),
            'total_uploads': total_uploads,
            'successful_uploads': successful_uploads,
            'failed_uploads': failed_uploads
        }


def upload_all_videos(config):
    """Функция для использования в Launcher.py"""
    uploader = VKUploader(config)
    return uploader.upload_all_videos()


if __name__ == "__main__":
    # Для тестирования
    with open('config/config.json', 'r', encoding='utf-8') as f:
        config = json.load(f)

    upload_all_videos(config)
