import asyncio
import logging
import sqlite3
import json
import hashlib
from datetime import datetime
from typing import Optional, List
from aiogram import Bot, Dispatcher, types, F
from aiogram.client.default import DefaultBotProperties
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.filters import Command, CommandObject
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from aiogram.enums import ParseMode, ChatMemberStatus
from aiogram.utils.keyboard import InlineKeyboardBuilder

# ⚙️ Конфигурация
API_TOKEN = '8222633582:AAHpkkBk-Ex_E6K8fYsNXPIcJ8Up5_1WqMU'
ADMIN_IDS = [8204782464,7133563147]
BOT_USERNAME = 'Toxicrandom_bot'

# 🤖 Инициализация бота (исправленный парсер HTML)
bot = Bot(
    token=API_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML)
)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

# Отключаем лишние логи
logging.basicConfig(level=logging.INFO)
for logger_name in ['aiogram', 'asyncio']:
    logging.getLogger(logger_name).setLevel(logging.WARNING)


# 🗄️ База данных
class Database:
    def __init__(self):
        self.conn = sqlite3.connect('bot_with_date.db', check_same_thread=False)
        self.init_db()

    def init_db(self):
        cursor = self.conn.cursor()

        # Пользователи
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # Посты с каналами и датой окончания
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_hash TEXT UNIQUE,
                photo_id TEXT,
                description TEXT,
                prizes TEXT,
                conditions TEXT,
                channels TEXT,
                end_date TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        self.conn.commit()

    def add_user(self, user_id: int, username: str):
        cursor = self.conn.cursor()
        cursor.execute('''
            INSERT OR IGNORE INTO users (user_id, username) VALUES (?, ?)
        ''', (user_id, username))
        self.conn.commit()

    def save_post(self, data: dict, channels: List[str], end_date: str) -> str:
        cursor = self.conn.cursor()

        # Создаем хэш для идентификации поста
        post_data = json.dumps(data, sort_keys=True) + json.dumps(channels, sort_keys=True) + end_date
        post_hash = hashlib.md5(post_data.encode()).hexdigest()[:10]

        cursor.execute('''
            INSERT OR REPLACE INTO posts (post_hash, photo_id, description, prizes, conditions, channels, end_date)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (post_hash, data['photo'], data['description'], data['prizes'], data['conditions'], json.dumps(channels),
              end_date))

        self.conn.commit()
        return post_hash

    def get_post(self, post_hash: str):
        cursor = self.conn.cursor()
        cursor.execute('SELECT * FROM posts WHERE post_hash = ?', (post_hash,))
        row = cursor.fetchone()
        if row:
            return {
                'id': row[0],
                'hash': row[1],
                'photo_id': row[2],
                'description': row[3],
                'prizes': row[4],
                'conditions': row[5],
                'channels': json.loads(row[6]) if row[6] else [],
                'end_date': row[7]
            }
        return None

    def get_all_users(self):
        cursor = self.conn.cursor()
        cursor.execute('SELECT user_id FROM users')
        return [row[0] for row in cursor.fetchall()]


db = Database()


# 🎯 Состояния
class CreatePostState(StatesGroup):
    photo = State()
    description = State()
    prizes = State()
    conditions = State()
    channels = State()
    end_date = State()
    end_time = State()


class BroadcastState(StatesGroup):
    message = State()


# 🔍 Функция проверки подписки
async def check_subscription(channel: str, user_id: int) -> bool:
    """Проверяет подписку пользователя на канал"""
    try:
        channel = channel.strip()
        if not channel:
            return True

        channel_id = None

        if channel.startswith('@'):
            channel_id = channel[1:]
        elif 't.me/' in channel:
            parts = channel.rstrip('/').split('/')
            channel_id = parts[-1]
            if channel_id.startswith('+'):
                channel_id = channel_id[1:]
        else:
            channel_id = channel

        if not channel_id:
            return False

        try:
            chat = await bot.get_chat(f"@{channel_id}")
        except Exception as e:
            try:
                chat = await bot.get_chat(channel_id)
            except:
                return False

        try:
            member = await bot.get_chat_member(chat.id, user_id)
            return member.status in [
                ChatMemberStatus.MEMBER,
                ChatMemberStatus.ADMINISTRATOR,
                ChatMemberStatus.CREATOR
            ]
        except:
            return False

    except Exception as e:
        return False


# 🎨 Клавиатуры
def get_admin_menu():
    builder = InlineKeyboardBuilder()
    builder.button(text="➕ Создать пост", callback_data="create_post")
    builder.button(text="📢 Рассылка", callback_data="broadcast")
    builder.adjust(1)
    return builder.as_markup()


def get_cancel_kb():
    builder = InlineKeyboardBuilder()
    builder.button(text="❌ Отмена", callback_data="cancel")
    return builder.as_markup()


def get_confirm_kb():
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Да", callback_data="confirm_send")
    builder.button(text="❌ Нет", callback_data="cancel")
    builder.adjust(2)
    return builder.as_markup()


def create_button(post_hash: str):
    """Кнопка УЧАСТВОВАТЬ! с ссылкой на пост"""
    builder = InlineKeyboardBuilder()
    builder.button(
        text="🎯 УЧАСТВОВАТЬ!",
        url=f"https://t.me/{BOT_USERNAME}?start={post_hash}"
    )
    return builder.as_markup()


def get_subscribe_buttons(channels: List[str], post_hash: str):
    """Кнопки для подписки на каналы"""
    builder = InlineKeyboardBuilder()

    for channel in channels:
        if channel.startswith('@'):
            url = f"https://t.me/{channel[1:]}"
        elif 't.me/' in channel:
            url = channel if channel.startswith('http') else f"https://{channel}"
        else:
            url = f"https://t.me/{channel}"

        builder.button(text=f"📢 Подписаться на {channel}", url=url)

    builder.button(text="🔄 Проверить подписки", callback_data=f"check_{post_hash}")
    builder.adjust(1)
    return builder.as_markup()


# 📝 Форматирование текста без проблемных тегов
def format_text(text: str) -> str:
    """Форматирует текст для безопасного отображения в HTML"""
    # Экранируем HTML-символы
    text = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    return text


# ✨ Основные команды
@dp.message(Command("start"))
async def cmd_start(message: types.Message, command: Optional[CommandObject] = None):
    user = message.from_user
    db.add_user(user.id, user.username)

    # Если есть параметр (ссылка на пост)
    if command and command.args:
        post_hash = command.args
        await handle_post_participation(message, post_hash)
        return

    if user.id in ADMIN_IDS:
        # Используем clean HTML без проблемных тегов
        await message.answer("<b>👑 Админ-панель</b>", reply_markup=get_admin_menu())
    else:
        await message.answer("<b>🎉 Добро пожаловать!</b>\n\nНажимай кнопку УЧАСТВОВАТЬ! в розыгрышах")


@dp.message(Command("admin"))
async def cmd_admin(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    await message.answer("<b>👑 Админ-панель</b>", reply_markup=get_admin_menu())


# 🔄 Обработка участия в розыгрыше
async def handle_post_participation(message: types.Message, post_hash: str):
    """Обрабатывает нажатие на кнопку УЧАСТВОВАТЬ!"""
    user = message.from_user

    post = db.get_post(post_hash)
    if not post:
        await message.answer("❌ Этот розыгрыш не найден или устарел")
        return

    channels = post['channels']
    not_subscribed = []

    for channel in channels:
        if not await check_subscription(channel, user.id):
            not_subscribed.append(channel)

    if not_subscribed:
        # Формируем текст без HTML тегов
        channels_text = "\n".join([f"• {ch}" for ch in not_subscribed])
        await message.answer(
            f"❌ <b>Для участия необходимо подписаться на каналы:</b>\n\n{channels_text}\n\n"
            f"Подпишитесь и нажмите \"Проверить подписки\"",
            reply_markup=get_subscribe_buttons(not_subscribed, post_hash)
        )
        return

    # Все подписки есть
    await message.answer(
        "<b>🎉 Вы участвуете в розыгрыше!</b>\n\n"
        "✅ Ваше участие подтверждено\n"
        "🍀 Удачи в розыгрыше!"
    )


# 🔄 Проверка подписок по callback
@dp.callback_query(F.data.startswith("check_"))
async def check_subscriptions_callback(callback: CallbackQuery):
    post_hash = callback.data.split("_")[1]
    user_id = callback.from_user.id

    post = db.get_post(post_hash)
    if not post:
        await callback.answer("❌ Розыгрыш не найден", show_alert=True)
        return

    not_subscribed = []
    for channel in post['channels']:
        if not await check_subscription(channel, user_id):
            not_subscribed.append(channel)

    if not_subscribed:
        channels_text = "\n".join([f"• {ch}" for ch in not_subscribed])
        await callback.message.edit_text(
            f"❌ <b>Вы все еще не подписаны на каналы:</b>\n\n{channels_text}\n\n"
            f"Подпишитесь и нажмите \"Проверить подписки\"",
            reply_markup=get_subscribe_buttons(not_subscribed, post_hash)
        )
    else:
        await callback.message.edit_text(
            "<b>🎉 Вы участвуете в розыгрыше!</b>\n\n"
            "✅ Ваше участие подтверждено\n"
            "🍀 Удачи в розыгрыше!"
        )

    await callback.answer()


# 🔄 Callback обработчики админ-панели
@dp.callback_query(F.data == "create_post")
async def create_post_handler(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(CreatePostState.photo)
    await callback.message.answer("<b>📸 Создание поста</b>\n\nОтправьте фото:", reply_markup=get_cancel_kb())
    await callback.answer()


@dp.callback_query(F.data == "broadcast")
async def broadcast_handler(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(BroadcastState.message)
    await callback.message.answer("<b>📢 Рассылка</b>\n\nОтправьте сообщение для рассылки:",
                                  reply_markup=get_cancel_kb())
    await callback.answer()


@dp.callback_query(F.data == "cancel")
async def cancel_handler(callback: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.answer("❌ Отменено", reply_markup=get_admin_menu())
    await callback.answer()


# 📝 Создание поста (с датой окончания)
@dp.message(CreatePostState.photo, F.photo)
async def process_photo(message: types.Message, state: FSMContext):
    await state.update_data(photo=message.photo[-1].file_id)
    await state.set_state(CreatePostState.description)
    await message.answer("<b>📝 Описание розыгрыша:</b>")


@dp.message(CreatePostState.description)
async def process_description(message: types.Message, state: FSMContext):
    await state.update_data(description=message.text)
    await state.set_state(CreatePostState.prizes)
    await message.answer("<b>🏆 Призовые места</b> (каждый с новой строки):")


@dp.message(CreatePostState.prizes)
async def process_prizes(message: types.Message, state: FSMContext):
    await state.update_data(prizes=message.text)
    await state.set_state(CreatePostState.conditions)
    await message.answer("<b>📋 Условия участия:</b>")


@dp.message(CreatePostState.conditions)
async def process_conditions(message: types.Message, state: FSMContext):
    await state.update_data(conditions=message.text)
    await state.set_state(CreatePostState.channels)
    await message.answer(
        "<b>🔗 Обязательные каналы для подписки</b> (каждый с новой строки):\n\nПример:\n@channel1\nhttps://t.me/channel2\nchannel3")


@dp.message(CreatePostState.channels)
async def process_channels(message: types.Message, state: FSMContext):
    channels = [ch.strip() for ch in message.text.split('\n') if ch.strip()]

    if not channels:
        await message.answer("❌ Нужно указать хотя бы один канал")
        return

    await state.update_data(channels=channels)
    await state.set_state(CreatePostState.end_date)
    await message.answer("<b>📅 Дата окончания розыгрыша</b> (формат: ДД.ММ.ГГГГ):\n\nПример: 25.12.2024")


@dp.message(CreatePostState.end_date)
async def process_end_date(message: types.Message, state: FSMContext):
    try:
        # Проверяем корректность даты
        end_date = datetime.strptime(message.text, "%d.%m.%Y").date()
        await state.update_data(end_date=message.text)
        await state.set_state(CreatePostState.end_time)
        await message.answer("<b>⏰ Время окончания розыгрыша</b> (формат: ЧЧ:ММ):\n\nПример: 20:00")
    except ValueError:
        await message.answer("❌ Неверный формат даты. Используйте ДД.ММ.ГГГГ\nПример: 25.12.2024")


@dp.message(CreatePostState.end_time)
async def process_end_time(message: types.Message, state: FSMContext):
    try:
        data = await state.get_data()

        # Проверяем корректность времени
        end_time = datetime.strptime(message.text, "%H:%M").time()

        # Объединяем дату и время
        end_datetime_str = f"{data['end_date']} {message.text}"

        # Форматируем текст для безопасности
        description = format_text(data['description'])
        prizes = format_text(data['prizes'])
        conditions = format_text(data['conditions'])

        # Сохраняем пост в БД
        post_hash = db.save_post({
            'photo': data['photo'],
            'description': data['description'],
            'prizes': data['prizes'],
            'conditions': data['conditions']
        }, data['channels'], end_datetime_str)

        # Формируем красивый пост с датой окончания
        post_text = (
                f"{description}\n\n"
                f"<b>🏆 Призовые места:</b>\n{prizes}\n\n"
                f"<b>📋 Условия участия:</b>\n{conditions}\n\n"
                f"<b>🔗 Обязательные каналы:</b>\n" +
                "\n".join([f"{i + 1}. {ch}" for i, ch in enumerate(data['channels'])]) +
                f"\n\n<b>⏰ Итоги подведем:</b> {end_datetime_str}\n\n"
                f"<i>Участие подтверждается кнопкой ниже</i>"
        )

        # Отправляем пост админу
        await message.answer_photo(
            photo=data['photo'],
            caption=post_text,
            reply_markup=create_button(post_hash)
        )

        await message.answer(
            f"<b>✅ Пост создан!</b>\n\n"
            f"Перешлите этот пост в чаты.\n"
            f"Кнопка ведет на бота: @{BOT_USERNAME}\n\n"
            f"<i>Розыгрыш завершится: {end_datetime_str}</i>",
            reply_markup=get_admin_menu()
        )

        await state.clear()

    except ValueError:
        await message.answer("❌ Неверный формат времени. Используйте ЧЧ:ММ\nПример: 20:00")
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}")
        await state.clear()


# 📢 Рассылка
@dp.message(BroadcastState.message)
async def process_broadcast(message: types.Message, state: FSMContext):
    text = message.text or message.caption or "📢 Сообщение"

    await state.update_data({
        'text': text,
        'has_photo': bool(message.photo),
        'photo_id': message.photo[-1].file_id if message.photo else None
    })

    users = db.get_all_users()

    preview = f"📝 {text[:100]}..." if len(text) > 100 else text

    await message.answer(
        f"<b>📢 Подтверждение рассылки</b>\n\n"
        f"{preview}\n\n"
        f"👥 Получателей: {len(users)}",
        reply_markup=get_confirm_kb()
    )


@dp.callback_query(F.data == "confirm_send")
async def send_broadcast(callback: CallbackQuery, state: FSMContext):
    try:
        data = await state.get_data()
        users = db.get_all_users()

        await callback.message.edit_text(f"📤 Отправляю... 0/{len(users)}")

        success = 0
        for i, user_id in enumerate(users, 1):
            try:
                if data['has_photo']:
                    await bot.send_photo(user_id, data['photo_id'], caption=data['text'])
                else:
                    await bot.send_message(user_id, data['text'])
                success += 1
            except:
                pass

            if i % 10 == 0:
                await callback.message.edit_text(f"📤 Отправляю... {i}/{len(users)}")

            await asyncio.sleep(0.03)

        await callback.message.edit_text(f"✅ Отправлено {success}/{len(users)}")

    except Exception as e:
        await callback.message.edit_text(f"❌ Ошибка: {e}")

    await state.clear()
    await callback.answer()


# 🚀 Запуск
async def main():
    print("=" * 50)
    print("🤖 БОТ С ПРОВЕРКОЙ ПОДПИСОК И ДАТОЙ ОКОНЧАНИЯ")
    print("=" * 50)
    print(f"👑 Админ: {ADMIN_IDS[0]}")
    print(f"🌐 Бот: @{BOT_USERNAME}")
    print("=" * 50)
    print("📌 Функционал:")
    print("  1. Создание постов с кнопкой УЧАСТВОВАТЬ!")
    print("  2. Проверка подписок на каналы")
    print("  3. Дата и время окончания розыгрыша")
    print("  4. Рассылка сообщений")
    print("=" * 50)

    try:
        await dp.start_polling(bot, skip_updates=True)
    except KeyboardInterrupt:
        print("\n🛑 Бот остановлен")
    except Exception as e:
        print(f"❌ Ошибка: {e}")


if __name__ == "__main__":
    asyncio.run(main())