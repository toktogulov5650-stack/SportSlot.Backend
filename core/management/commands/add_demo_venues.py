"""Добавляет 20 демонстрационных площадок (по 4 на каждый вид спорта).

    python manage.py add_demo_venues
    python manage.py add_demo_venues --owner football@gmail.com   # все на одного владельца

Площадки выдуманные: нужны, чтобы приложение выглядело живым, пока не добавлены настоящие.
Команду можно запускать повторно: существующие (владелец + название) пропускаются.
Фото берутся из папки --photos по имени <slug>.jpg, если файл есть.
"""
from pathlib import Path

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand

from core import services
from core.models import Venue

OWNERS = {
    'Футбол': 'football@gmail.com',
    'Теннис': 'tennis-owner@example.com',
    'Волейбол': 'volleyball-owner@example.com',
    'Баскетбол': 'basketball-owner@example.com',
    'Бильярд': 'football@gmail.com',
}

# slug, спорт, название, адрес, цена, рейтинг, покрытие, формат, открытие, закрытие, удобства
VENUES = [
    ('football-alay-arena', 'Футбол', 'Алай Арена', 'г. Ош, ул. Курманжан Датка, 112', 1800, 4.8, 'Газон', '11×11', 8, 23, ['parking', 'shower', 'lockers', 'lighting', 'seats']),
    ('football-zhasyl-maidan', 'Футбол', 'Жашыл Майдан', 'г. Ош, ул. Ленина, 54', 1200, 4.6, 'Искусств.', '7×7', 9, 23, ['parking', 'lighting', 'lockers']),
    ('football-sulaiman-field', 'Футбол', 'Сулайман Филд', 'г. Ош, ул. Масалиева, 31', 1000, 4.5, 'Искусств.', '6×6', 10, 24, ['lighting', 'shower', 'cafe']),
    ('football-nur-mini', 'Футбол', 'Нур Мини-Футбол', 'г. Ош, ул. Алымбека Датки, 9', 900, 4.3, 'Искусств.', '5×5', 10, 23, ['lighting', 'lockers']),

    ('tennis-osh-club', 'Теннис', 'Ош Теннис Клуб', 'г. Ош, ул. Исанова, 27', 1100, 4.9, 'Хард', '2–4', 8, 22, ['parking', 'shower', 'lockers', 'rental']),
    ('tennis-ak-korot', 'Теннис', 'Ак Корт', 'г. Ош, ул. Монуева, 18', 900, 4.6, 'Грунт', '2–4', 9, 21, ['lighting', 'lockers', 'rental']),
    ('tennis-sai-court', 'Теннис', 'Сай Корт', 'г. Ош, ул. Сай-Бою, 6', 800, 4.4, 'Хард', '2–4', 9, 22, ['parking', 'lighting']),
    ('tennis-olymp', 'Теннис', 'Олимп Крытый Корт', 'г. Ош, ул. Навои, 77', 1400, 4.8, 'Хард', '2–4', 8, 23, ['parking', 'shower', 'lockers', 'cafe', 'rental']),

    ('volleyball-aibek-hall', 'Волейбол', 'Спорт Холл Айбек', 'г. Ош, ул. Раззакова, 15', 1300, 4.7, 'Паркет', '6×6', 9, 23, ['parking', 'shower', 'lockers']),
    ('volleyball-dostuk', 'Волейбол', 'Достук Арена', 'г. Ош, ул. Кыргызстан, 40', 1100, 4.5, 'Паркет', '6×6', 10, 22, ['lighting', 'lockers', 'seats']),
    ('volleyball-beach-osh', 'Волейбол', 'Пляж Ош', 'г. Ош, ул. Нооруз, 3', 700, 4.4, 'Песок', '4×4', 10, 21, ['lighting', 'cafe']),
    ('volleyball-alatoo', 'Волейбол', 'Ала-Тоо Зал', 'г. Ош, ул. Барпы, 21', 1000, 4.3, 'Паркет', '6×6', 9, 22, ['shower', 'lockers', 'wifi']),

    ('basketball-hoop-center', 'Баскетбол', 'Хуп Центр', 'г. Ош, ул. Навои, 120', 1100, 4.8, 'Паркет', '5×5', 9, 23, ['parking', 'shower', 'lockers', 'seats']),
    ('basketball-street-osh', 'Баскетбол', 'Стрит Ош', 'г. Ош, ул. Шакирова, 14', 600, 4.5, 'Резина', '3×3', 10, 22, ['lighting']),
    ('basketball-dunk', 'Баскетбол', 'Данк Холл', 'г. Ош, ул. Ленина, 98', 1200, 4.7, 'Паркет', '5×5', 9, 23, ['parking', 'lockers', 'wifi', 'cafe']),
    ('basketball-tigers', 'Баскетбол', 'Тигры Арена', 'г. Ош, ул. Курманжан Датка, 66', 1000, 4.4, 'Паркет', '5×5', 10, 22, ['lighting', 'shower', 'lockers']),

    ('billiards-king', 'Бильярд', 'Кинг Бильярд', 'г. Ош, ул. Ленина, 30', 350, 4.7, 'Сукно', '2–4', 12, 24, ['cafe', 'wifi', 'parking']),
    ('billiards-pyramid', 'Бильярд', 'Пирамида', 'г. Ош, ул. Алымбека Датки, 44', 300, 4.5, 'Сукно', '2–4', 11, 24, ['cafe', 'wifi']),
    ('billiards-royal', 'Бильярд', 'Роял Клуб', 'г. Ош, ул. Масалиева, 70', 400, 4.8, 'Сукно', '2–4', 14, 24, ['cafe', 'wifi', 'parking', 'lockers']),
    ('billiards-ostrov', 'Бильярд', 'Остров', 'г. Ош, ул. Раззакова, 8', 280, 4.3, 'Сукно', '2–4', 12, 24, ['cafe']),
]


class Command(BaseCommand):
    help = 'Добавляет 20 демонстрационных площадок (по 4 на вид спорта).'

    def add_arguments(self, parser):
        parser.add_argument('--owner', help='Email владельца для всех площадок (по умолчанию по виду спорта)')
        parser.add_argument('--photos', help='Папка с фото, файлы называются <slug>.jpg')

    def handle(self, *args, **opts):
        photos = Path(opts['photos']).expanduser() if opts.get('photos') else None
        phone = iter(f'+99670100{n:04d}' for n in range(1, 100))
        added = 0
        for slug, sport, name, addr, price, rating, surface, cap, o, c, amen in VENUES:
            email = opts.get('owner') or OWNERS[sport]
            owner = User.objects.filter(email=email).first()
            if owner is None:
                self.stderr.write(f'нет владельца {email}, пропущено: {name}')
                continue
            venue, created = Venue.objects.get_or_create(owner=owner, name=name, defaults=dict(
                sport=sport, address=addr, phone=next(phone), price=price, rating=rating, surface=surface,
                capacity=cap, open_hour=o, close_hour=c, amenities=amen))
            added += created
            self.stdout.write(f"{'добавлена' if created else 'уже была'}: {sport} / {name}")
            f = photos / f'{slug}.jpg' if photos else None
            if f and f.exists():
                try:
                    services.save_photo(venue, f.read_bytes())
                except services.PhotoError as e:
                    self.stderr.write(f'  фото {f.name} не принято: {e}')
        self.stdout.write(f'Готово: добавлено {added} из {len(VENUES)}')
