import os
import subprocess
import json
import sys
from pathlib import Path

def install_dependencies():
    """Установка зависимостей из requirements.txt"""
    try:
        print("🔧 Проверка и установка зависимостей...")
        subprocess.run([sys.executable, '-m', 'pip', 'install', '-r', 'requirements.txt'], check=True)
        print("✅ Зависимости успешно установлены")
    except subprocess.CalledProcessError as e:
        print(f"⚠️ Ошибка при установке зависимостей: {e}")
        print("Продолжаем выполнение...")
    except Exception as e:
        print(f"⚠️ Неожиданная ошибка при установке зависимостей: {e}")
        print("Продолжаем выполнение...")

def load_config():
    """Загрузка конфигурации из config/config.json"""
    config_path = Path(__file__).parent / 'config/config.json'
    with open(config_path, 'r', encoding='utf-8') as f:
        return json.load(f)

def show_menu():
    """Показать меню выбора действий"""
    print("\n=== VK VIDEO PROCESSOR ===")
    print("1. Обработать видео")
    print("2. Загрузить видео в ВК")
    print("3. Обработать и загрузить видео")
    print("4. Показать статистику")
    print("0. Выход")
    return input("Выберите действие (0-4): ").strip()

def show_statistics(config):
    """Показать статистику файлов"""
    print("\n📊 СТАТИСТИКА:")

    # Исходные видео
    input_folder = Path(config['video_processing']['input_folder'])
    if input_folder.exists():
        video_extensions = {'.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.webm'}
        input_videos = [f for f in input_folder.iterdir() if f.is_file() and f.suffix.lower() in video_extensions]
        print(f"📁 Исходных видео: {len(input_videos)}")
    else:
        print(f"📁 Папка исходных видео не найдена: {input_folder}")

    # Обработанные видео
    output_folder = Path(config['video_processing']['output_folder'])
    if output_folder.exists():
        processed_videos = [f for f in output_folder.iterdir() if f.name.startswith('short_') and f.suffix.lower() == '.mp4']
        print(f"🎬 Обработанных видео: {len(processed_videos)}")
    else:
        print(f"🎬 Папка обработанных видео не найдена: {output_folder}")

    # Названия и описания (используем абсолютные пути)
    script_dir = Path(__file__).parent
    titles_file = script_dir / config['paths']['titles_file']
    desc_file = script_dir / config['paths']['description_file']

    if titles_file.exists():
        with open(titles_file, 'r', encoding='utf-8') as f:
            titles_count = len([line.strip() for line in f if line.strip()])
        print(f"📝 Названий в файле: {titles_count}")
    else:
        print(f"📝 Файл названий не найден: {titles_file}")

    if desc_file.exists():
        print(f"📄 Файл описания найден: {desc_file}")
    else:
        print(f"📄 Файл описания не найден: {desc_file}")

def main():
    os.chdir(Path(__file__).resolve().parent)
    print("🚀 Инициализация VK Video Processor...")

    try:
        config = load_config()
        print("✅ Конфигурация загружена")
    except Exception as e:
        print(f"❌ Ошибка загрузки конфигурации: {e}")
        return

    # Зависимости устанавливаются вручную: pip install -r requirements.txt

    while True:
        choice = show_menu()

        if choice == '0':
            print("👋 До свидания!")
            break
        elif choice == '1':
            print("\n🎬 Запуск обработки видео...")
            try:
                from process_video import process_all_videos
                result = process_all_videos(config)
                if result:
                    print(f"✅ Обработано видео: {result[0]}, ошибок: {result[1]}")
            except Exception as e:
                print(f"❌ Ошибка при обработке видео: {e}")

        elif choice == '2':
            print("\n📤 Запуск загрузки в ВК...")
            try:
                from upload_vk import upload_all_videos
                result = upload_all_videos(config)
                if result:
                    print(f"✅ Загружено: {result['successful_uploads']}/{result['total_uploads']}")
            except Exception as e:
                print(f"❌ Ошибка при загрузке в ВК: {e}")

        elif choice == '3':
            print("\n🔄 Запуск полного цикла: обработка + загрузка...")
            try:
                # Сначала обработка
                from process_video import process_all_videos
                process_result = process_all_videos(config)
                if process_result and process_result[0] > 0:
                    print(f"✅ Обработано видео: {process_result[0]}")

                    # Затем загрузка
                    from upload_vk import upload_all_videos
                    upload_result = upload_all_videos(config)
                    if upload_result:
                        print(f"✅ Загружено: {upload_result['successful_uploads']}/{upload_result['total_uploads']}")
                else:
                    print("⚠️ Нет видео для загрузки")
            except Exception as e:
                print(f"❌ Ошибка при выполнении полного цикла: {e}")

        elif choice == '4':
            show_statistics(config)

        else:
            print("❌ Неверный выбор. Попробуйте снова.")

        input("\nНажмите Enter для продолжения...")


if __name__ == '__main__':
    main()
