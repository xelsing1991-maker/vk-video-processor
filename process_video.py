import os
import json
import subprocess
import time
import re
import logging
from pathlib import Path


class VideoProcessor:
    def __init__(self, config):
        """Инициализация процессора видео с конфигурацией"""
        self.config = config['video_processing']
        self.paths = config['paths']
        self.setup_logging(config['logging'])
        self.create_directories()

    def setup_logging(self, logging_config):
        """Настройка логирования"""
        log_file = Path(logging_config['file'])
        log_file.parent.mkdir(parents=True, exist_ok=True)

        # Создаем отдельный лог файл для обработки видео
        video_log_file = log_file.parent / 'video_processing.log'

        # Настраиваем логгер для обработки видео
        self.logger = logging.getLogger('video_processor')
        if not self.logger.handlers:
            formatter = logging.Formatter(logging_config['format'])

            # Файловый хендлер
            file_handler = logging.FileHandler(video_log_file, encoding='utf-8')
            file_handler.setFormatter(formatter)

            # Консольный хендлер
            console_handler = logging.StreamHandler()
            console_handler.setFormatter(formatter)

            self.logger.addHandler(file_handler)
            self.logger.addHandler(console_handler)
            self.logger.setLevel(getattr(logging, logging_config['level']))

    def create_directories(self):
        """Создание необходимых директорий"""
        Path(self.config['input_folder']).mkdir(parents=True, exist_ok=True)
        Path(self.config['output_folder']).mkdir(parents=True, exist_ok=True)
        Path(self.paths['data_folder']).mkdir(parents=True, exist_ok=True)
        Path(self.paths['logs_folder']).mkdir(parents=True, exist_ok=True)

        self.logger.info(f"Папки созданы: {self.config['input_folder']}, {self.config['output_folder']}")

    def get_video_info(self, video_path):
        """Получение информации о видео через ffprobe"""
        try:
            cmd = [
                'ffprobe', '-v', 'quiet', '-print_format', 'json',
                '-show_format', '-show_streams', str(video_path)
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, check=True)
            return json.loads(result.stdout)
        except subprocess.CalledProcessError as e:
            self.logger.error(f"Ошибка получения информации о видео {video_path}: {e}")
            return None
        except json.JSONDecodeError:
            self.logger.error(f"Ошибка парсинга JSON для видео {video_path}")
            return None

    def calculate_speed_factor(self, duration):
        """Вычисление коэффициента ускорения для достижения максимальной длительности"""
        max_duration = self.config['max_duration']
        if duration <= max_duration:
            return 1.0

        speed_factor = duration / max_duration
        self.logger.info(f"Видео будет ускорено в {speed_factor:.2f} раз ({duration:.1f}с → {max_duration}с)")
        return speed_factor

    def parse_progress(self, line, original_duration, speed_factor):
        """Парсинг прогресса из вывода ffmpeg"""
        time_match = re.search(r'time=(\d{2}):(\d{2}):(\d{2})\.(\d{2})', line)
        if time_match:
            hours, minutes, seconds, centiseconds = map(int, time_match.groups())
            current_output_time = hours * 3600 + minutes * 60 + seconds + centiseconds / 100

            processed_original_time = current_output_time * speed_factor

            if original_duration > 0:
                progress = (processed_original_time / original_duration) * 100
                return min(progress, 100)
        return None

    def run_ffmpeg_with_progress(self, cmd, duration, speed_factor=1.0):
        """Запуск ffmpeg с отображением прогресса"""
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            bufsize=1
        )

        last_progress = 0
        stderr_output = []

        while True:
            line = process.stderr.readline()
            if not line:
                break

            stderr_output.append(line)

            progress = self.parse_progress(line, duration, speed_factor)
            if progress is not None and progress > last_progress:
                last_progress = progress
                bar_length = 30
                filled_length = int(bar_length * progress / 100)
                bar = '█' * filled_length + '░' * (bar_length - filled_length)
                print(f'\rПрогресс: [{bar}] {progress:.1f}%', end='', flush=True)

        process.wait()
        print()  # Новая строка после прогресс-бара

        if process.returncode != 0:
            error_output = ''.join(stderr_output)
            raise subprocess.CalledProcessError(process.returncode, cmd, stderr=error_output)

        return process.returncode

    def process_video(self, video_file):
        """Обработка одного видео файла"""
        input_path = Path(self.config['input_folder']) / video_file
        output_path = Path(self.config['output_folder']) / f"short_{video_file}"

        if not input_path.exists():
            self.logger.error(f"Файл не найден: {input_path}")
            return False

        self.logger.info(f"Обработка видео: {video_file}")

        # Получаем информацию о видео
        video_info = self.get_video_info(input_path)
        if not video_info:
            return False

        # Находим видео поток
        video_stream = None
        for stream in video_info['streams']:
            if stream['codec_type'] == 'video':
                video_stream = stream
                break

        if not video_stream:
            self.logger.error(f"Видео поток не найден в файле: {video_file}")
            return False

        # Получаем параметры видео
        duration = float(video_info['format']['duration'])
        width = int(video_stream['width'])
        height = int(video_stream['height'])

        self.logger.info(f"Исходные параметры: {width}x{height}, длительность: {duration:.1f}с")

        # Вычисляем коэффициент ускорения
        speed_factor = self.calculate_speed_factor(duration)

        # Настройки для 9:16 формата
        target_width = self.config['target_resolution']['width']
        target_height = self.config['target_resolution']['height']

        # Создаем команду ffmpeg
        temp_output = output_path.with_suffix('.temp.mp4')

        # Правильная команда для ускорения видео и аудио одновременно
        if speed_factor > 1.0:
            video_filter = f'setpts={1/speed_factor}*PTS,scale={target_width}:{target_height}:force_original_aspect_ratio=increase,crop={target_width}:{target_height}'
            audio_filter = f'atempo={speed_factor}'

            # Ограничиваем atempo максимальным значением 2.0
            if speed_factor > 2.0:
                atempo_steps = []
                remaining_factor = speed_factor
                while remaining_factor > 2.0:
                    atempo_steps.append('atempo=2.0')
                    remaining_factor /= 2.0
                if remaining_factor > 1.0:
                    atempo_steps.append(f'atempo={remaining_factor}')
                audio_filter = ','.join(atempo_steps)
        else:
            video_filter = f'scale={target_width}:{target_height}:force_original_aspect_ratio=increase,crop={target_width}:{target_height}'
            audio_filter = 'anull'

        cmd = [
            'ffmpeg', '-y', '-progress', 'pipe:2', '-i', str(input_path),
            '-filter:v', video_filter,
            '-filter:a', audio_filter,
            '-c:v', self.config['video_settings']['codec'],
            '-c:a', self.config['audio_settings']['codec'],
            '-b:a', self.config['audio_settings']['bitrate'],
            '-preset', self.config['video_settings']['preset'],
            '-crf', str(self.config['video_settings']['crf']),
            str(temp_output)
        ]

        try:
            self.logger.info("Начало обработки...")
            start_time = time.time()

            self.run_ffmpeg_with_progress(cmd, duration, speed_factor)

            temp_output.rename(output_path)

            processing_time = time.time() - start_time
            self.logger.info(f"Видео успешно обработано за {processing_time:.1f}с: {output_path}")

            return True

        except subprocess.CalledProcessError as e:
            self.logger.error(f"Ошибка обработки видео: {e}")
            if hasattr(e, 'stderr') and e.stderr:
                self.logger.error(f"Ошибка ffmpeg: {e.stderr}")
            if temp_output.exists():
                temp_output.unlink()
            return False

    def get_video_files(self):
        """Получение списка видео файлов для обработки"""
        input_folder = Path(self.config['input_folder'])

        if not input_folder.exists():
            self.logger.error(f"Папка входных файлов не существует: {input_folder}")
            return []

        video_extensions = {'.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.webm'}

        video_files = [
            f for f in input_folder.iterdir()
            if f.is_file() and f.suffix.lower() in video_extensions
        ]

        return sorted(video_files, key=lambda x: x.name)

    def process_all_videos(self):
        """Обработка всех видео в папке входных файлов"""
        video_files = self.get_video_files()

        if not video_files:
            self.logger.warning(f"Видео файлы не найдены в папке: {self.config['input_folder']}")
            return

        self.logger.info(f"Найдено {len(video_files)} видео файлов для обработки")

        successful = 0
        failed = 0

        for video_file in video_files:
            if self.process_video(video_file.name):
                successful += 1
            else:
                failed += 1

        self.logger.info(f"Обработка завершена:")
        self.logger.info(f"Успешно обработано: {successful}")
        self.logger.info(f"Ошибок: {failed}")

        return successful, failed


def process_all_videos(config):
    """Функция для использования в Launcher.py"""
    processor = VideoProcessor(config)
    return processor.process_all_videos()


if __name__ == "__main__":
    # Для тестирования
    with open('config/config.json', 'r', encoding='utf-8') as f:
        config = json.load(f)

    process_all_videos(config)
