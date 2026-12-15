"""Добавляет реальные площадки Оша, подтверждённые по открытым данным (OpenStreetMap).

    python manage.py add_real_venues --owner football@gmail.com
    python manage.py add_real_venues --owner football@gmail.com --photos seed_photos

Фото ищутся по имени <slug>.jpg в указанной папке. Команду можно запускать повторно:
существующие площадки пропускаются. Цена и часы работы стадиона и «8 Шар» ориентировочные,
владелец поправляет их в приложении.
"""
from pathlib import Path

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError

from core import services
from core.models import Venue

# slug, спорт, название, адрес, телефон, цена, покрытие, формат, открытие, закрытие, удобства
VENUES = [
    ('stadium-suyumbaev', 'Футбол', 'Центральный стадион «Ош» им. А. Суюмбаева', 'г. Ош, ул. Орозбек Акимбаев',
     '', 2000, 'Газон', '11×11', 9, 22, ['lighting', 'seats']),
    ('billiards-8-shar', 'Бильярд', '8 Шар', 'г. Ош, ул. Мырзалы Аматова',
     '+996559040808', 300, 'Сукно', '2–4', 10, 24, []),
    ('billiards-altyn-kiy', 'Бильярд', 'Алтын Кий', 'г. Ош, ул. Абдуманап Мамыров',
     '', 300, 'Сукно', '2–4', 0, 24, []),
]


class Command(BaseCommand):
    help = 'Добавляет реальные площадки Оша (стадион Суюмбаева, бильярдные «8 Шар» и «Алтын Кий»).'

    def add_arguments(self, parser):
        parser.add_argument('--owner', required=True, help='Email владельца, на которого записать площадки')
        parser.add_argument('--photos', help='Папка с фото, файлы называются <slug>.jpg')

    def handle(self, *args, **opts):
        owner = User.objects.filter(email=opts['owner']).first()
        if owner is None:
            raise CommandError(f"Пользователь {opts['owner']} не найден")
        photos = Path(opts['photos']).expanduser() if opts.get('photos') else None

        for slug, sport, name, addr, phone, price, surface, cap, o, c, amen in VENUES:
            venue, created = Venue.objects.get_or_create(owner=owner, name=name, defaults=dict(
                sport=sport, address=addr, phone=phone, price=price, surface=surface, capacity=cap,
                open_hour=o, close_hour=c, amenities=amen))
            self.stdout.write(f"{'добавлена' if created else 'уже была'}: {name}")
            f = photos / f'{slug}.jpg' if photos else None
            if f and f.exists():
                try:
                    services.save_photo(venue, f.read_bytes())
                    self.stdout.write(f'  фото: {f.name}')
                except services.PhotoError as e:
                    self.stderr.write(f'  фото {f.name} не принято: {e}')
