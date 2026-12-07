"""Добавляет демонстрационные площадки в Оше: по 5 на каждый вид спорта и 4 демо-владельца.

    python manage.py seed_osh                      # площадки и владельцы
    python manage.py seed_osh --photos путь/к/папке   # заодно прикрепить фото

Фото ищутся по имени файла <slug>.jpg|.jpeg|.png|.webp (slug см. в списке VENUES ниже).
Команду можно запускать повторно: уже существующие площадки пропускаются, фото заменяются.
Пароли владельцев создаются случайными и записываются в файл demo_owners.txt (он не попадает в git).
Названия и телефоны вымышленные, это демонстрационные данные.
"""
import secrets
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.db import transaction

from core import services
from core.models import Profile, Venue

# спорт -> (email владельца, имя владельца)
OWNERS = {
    'Футбол': ('football-owner@example.com', 'Руслан'),
    'Теннис': ('tennis-owner@example.com', 'Мира'),
    'Волейбол': ('volleyball-owner@example.com', 'Эмил'),
    'Баскетбол': ('basketball-owner@example.com', 'Айгерим'),
}

# slug, спорт, название, адрес, цена, покрытие, формат, открытие, закрытие, удобства
VENUES = [
    ('football-osh-arena', 'Футбол', 'Osh Arena', 'г. Ош, ул. Курманжан Датка, 112', 2500, 'Газон', '11×11', 8, 23, ['parking', 'shower', 'lockers', 'lighting', 'cafe', 'seats']),
    ('football-sulaiman-field', 'Футбол', 'Sulaiman Field', 'г. Ош, ул. Масалиева, 54', 1500, 'Искусств.', '7×7', 9, 23, ['parking', 'lockers', 'lighting', 'rental']),
    ('football-jashtyk', 'Футбол', 'Jashtyk Stadium', 'г. Ош, ул. Ленина, 230', 1800, 'Газон', '10×10', 8, 22, ['parking', 'shower', 'lighting', 'seats']),
    ('football-mini-gol', 'Футбол', 'Mini Gol', 'г. Ош, ул. Монуева, 17', 900, 'Искусств.', '5×5', 10, 24, ['lighting', 'lockers', 'wifi', 'cafe']),
    ('football-olimp-city', 'Футбол', 'Olimp City', 'г. Ош, ул. Навои, 95', 1200, 'Искусств.', '5×5', 9, 23, ['parking', 'shower', 'lockers', 'lighting', 'rental']),

    ('tennis-osh-club', 'Теннис', 'Osh Tennis Club', 'г. Ош, ул. Исанова, 31', 1200, 'Хард', '2–4', 8, 22, ['parking', 'shower', 'lockers', 'lighting', 'rental', 'cafe']),
    ('tennis-ace-court', 'Теннис', 'Ace Court', 'г. Ош, ул. Монуева, 8', 900, 'Хард', '2–4', 9, 22, ['lighting', 'lockers', 'rental']),
    ('tennis-alatoo', 'Теннис', 'Ala-Too Tennis', 'г. Ош, ул. Курманжан Датка, 74', 800, 'Хард', '2–4', 8, 21, ['parking', 'lighting', 'seats']),
    ('tennis-net-point', 'Теннис', 'Net Point', 'г. Ош, ул. Токтогула, 40', 700, 'Хард', '2–4', 10, 22, ['lighting', 'wifi', 'cafe']),
    ('tennis-grand-slam', 'Теннис', 'Grand Slam Osh', 'г. Ош, ул. Ленина, 175', 1000, 'Хард', '2–4', 8, 23, ['parking', 'shower', 'lockers', 'lighting']),

    ('volleyball-sky', 'Волейбол', 'Sky Volley', 'г. Ош, ул. Исанова, 14', 1200, 'Паркет', '6×6', 9, 23, ['shower', 'lockers', 'lighting', 'wifi']),
    ('volleyball-beach-spike', 'Волейбол', 'Beach Spike', 'г. Ош, ул. Навои, 120', 900, 'Паркет', '6×6', 10, 22, ['parking', 'lighting', 'cafe', 'seats']),
    ('volleyball-alatoo', 'Волейбол', 'Ala-Too Volley', 'г. Ош, ул. Масалиева, 88', 1000, 'Паркет', '6×6', 9, 22, ['parking', 'lockers', 'lighting']),
    ('volleyball-block-hall', 'Волейбол', 'Block Hall', 'г. Ош, ул. Раззакова, 21', 800, 'Паркет', '6×6', 8, 22, ['lockers', 'shower', 'lighting', 'rental']),
    ('volleyball-center', 'Волейбол', 'Osh Volley Center', 'г. Ош, ул. Ленина, 301', 1500, 'Паркет', '6×6', 8, 24, ['parking', 'shower', 'lockers', 'lighting', 'cafe', 'seats']),

    ('basketball-hoop-center', 'Баскетбол', 'Hoop Center', 'г. Ош, ул. Навои, 120/1', 1400, 'Паркет', '5×5', 9, 23, ['parking', 'shower', 'lockers', 'lighting', 'seats']),
    ('basketball-dunk-arena', 'Баскетбол', 'Dunk Arena', 'г. Ош, ул. Курманжан Датка, 150', 1600, 'Паркет', '5×5', 8, 23, ['parking', 'shower', 'lockers', 'lighting', 'cafe', 'seats']),
    ('basketball-slam-court', 'Баскетбол', 'Slam Court', 'г. Ош, ул. Масалиева, 12', 1000, 'Паркет', '5×5', 10, 22, ['lighting', 'lockers', 'wifi']),
    ('basketball-osh-hall', 'Баскетбол', 'Osh Basket Hall', 'г. Ош, ул. Исанова, 55', 1200, 'Паркет', '5×5', 9, 22, ['parking', 'lockers', 'lighting', 'rental']),
    ('basketball-rim-time', 'Баскетбол', 'Rim Time', 'г. Ош, ул. Токтогула, 96', 900, 'Паркет', '5×5', 10, 23, ['lighting', 'shower', 'wifi']),
]

PHOTO_EXT = ('.jpg', '.jpeg', '.png', '.webp')


class Command(BaseCommand):
    help = 'Добавляет демо-площадки в Оше (по 5 на вид спорта) и демо-владельцев.'

    def add_arguments(self, parser):
        parser.add_argument('--photos', help='Папка с фото, файлы называются <slug>.jpg')

    def handle(self, *args, **opts):
        photos = Path(opts['photos']).expanduser() if opts.get('photos') else None
        if photos and not photos.is_dir():
            self.stderr.write(f'Папка с фото не найдена: {photos}')
            return

        creds = []
        owners = {}
        with transaction.atomic():
            for sport, (email, name) in OWNERS.items():
                user = User.objects.filter(username=email).first()
                if user is None:
                    password = secrets.token_urlsafe(9)
                    user = User.objects.create_user(username=email, email=email, password=password, first_name=name)
                    Profile.objects.create(user=user, role='owner')
                    creds.append((sport, email, password))
                owners[sport] = user

            added = skipped = 0
            for n, (slug, sport, name, addr, price, surface, cap, o, c, amen) in enumerate(VENUES, 1):
                owner = owners[sport]
                venue = Venue.objects.filter(owner=owner, name=name).first()
                if venue is None:
                    venue = Venue.objects.create(
                        owner=owner, sport=sport, name=name, address=addr, price=price, surface=surface,
                        capacity=cap, open_hour=o, close_hour=c, amenities=amen, rating=0,
                        phone=f'+99670000{n:04d}')
                    added += 1
                else:
                    skipped += 1
                if photos:
                    self._photo(venue, photos, slug)

        self.stdout.write(self.style.SUCCESS(f'Площадок добавлено: {added}, уже были: {skipped}'))
        if creds:
            path = Path(settings.BASE_DIR) / 'demo_owners.txt'
            from django.db import connection
            db = connection.settings_dict.get('HOST') or Path(str(connection.settings_dict.get('NAME'))).name
            with open(path, 'a', encoding='utf-8') as f:
                f.write(f'\n# база: {db}\n')
                for sport, email, password in creds:
                    f.write(f'{sport}: {email}  {password}\n')
            self.stdout.write(f'Создано демо-владельцев: {len(creds)}. Логины и пароли записаны в {path}')

    def _photo(self, venue, folder, slug):
        for ext in PHOTO_EXT:
            f = folder / f'{slug}{ext}'
            if f.exists():
                try:
                    services.save_photo(venue, f.read_bytes())
                    self.stdout.write(f'  фото: {venue.name} <- {f.name}')
                except services.PhotoError as e:
                    self.stderr.write(f'  фото {f.name} не принято: {e}')
                return
