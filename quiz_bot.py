import asyncio
import json
import os
import random
from pathlib import Path

import discord
from aiohttp import web
from discord import app_commands
from discord.ext import commands

# ================= CẤU HÌNH =================
QUESTIONS_FILE = "questions.json"
SCORES_FILE = "scores.json"
DIEM_CONG = 10   # Điểm cộng khi trả lời đúng
DIEM_TRU = 5     # Điểm trừ khi trả lời sai
DELAY_NEXT = 3   # Thời gian thông báo (giây) trước khi sang câu mới
# ============================================

BASE_DIR = Path(__file__).resolve().parent

DEFAULT_QUESTIONS = [
    {
        "question": "Thủ đô của Việt Nam là gì?",
        "options": ["TP. Hồ Chí Minh", "Hà Nội", "Đà Nẵng", "Huế"],
        "answer": 1,
    },
    {
        "question": "Vua Lý Thái Tổ dời đô từ Hoa Lư về Thăng Long vào năm nào?",
        "options": ["1009", "1010", "1015", "938"],
        "answer": 1,
    },
    {
        "question": "Hành tinh nào lớn nhất trong Hệ Mặt Trời?",
        "options": ["Trái Đất", "Sao Hỏa", "Sao Mộc", "Sao Thổ"],
        "answer": 2,
    },
    {
        "question": "Trong bảng tuần hoàn hóa học, ký hiệu 'O' là nguyên tố nào?",
        "options": ["Oxy", "Vàng", "Bạc", "Sắt"],
        "answer": 0,
    },
    {
        "question": "Quốc gia nào có diện tích lớn nhất thế giới?",
        "options": ["Trung Quốc", "Mỹ", "Canada", "Nga"],
        "answer": 3,
    },
]


def get_discord_token() -> str:
    raw = (
        os.getenv("DISCORD_TOKEN")
        or os.getenv("BOT_TOKEN")
        or os.getenv("TOKEN")
        or ""
    )
    token = raw.strip().strip('"').strip("'")
    if not token or len(token.split(".")) < 3:
        raise RuntimeError(
            "Token Discord không hợp lệ hoặc đang trống! "
            "Hãy đặt DISCORD_TOKEN trong Environment rồi deploy lại."
        )
    return token


TOKEN = get_discord_token()


class QuizBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(command_prefix="!", intents=intents)
        self.webserver_started = False

    async def setup_hook(self):
        guild_id_raw = os.getenv("GUILD_ID", "").strip()
        try:
            if guild_id_raw.isdigit():
                guild = discord.Object(id=int(guild_id_raw))
                self.tree.copy_global_to(guild=guild)
                synced = await self.tree.sync(guild=guild)
                print(f"[SYNC] Đã đồng bộ {len(synced)} lệnh cho guild {guild_id_raw}")
            else:
                synced = await self.tree.sync()
                print(f"[SYNC] Đã đồng bộ {len(synced)} lệnh global")
        except Exception as e:
            print(f"[ERROR] Lỗi sync slash command: {e}")

        if not self.webserver_started:
            self.webserver_started = True
            asyncio.create_task(start_webserver())


bot = QuizBot()

active_games: dict[int, bool] = {}
recent_questions: dict[int, list[str]] = {}
file_lock = asyncio.Lock()


async def health(request: web.Request) -> web.Response:
    return web.Response(text="OK")


async def start_webserver() -> None:
    app = web.Application()
    app.router.add_get("/", health)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    print(f"Webserver đang chạy ở port {port}")


def resolve_file_path(filename: str) -> Path:
    cwd_path = Path.cwd() / filename
    if cwd_path.exists():
        return cwd_path
    return BASE_DIR / filename


def load_json_sync(filename: str, default):
    path = resolve_file_path(filename)
    if not path.exists():
        return default
    with open(path, "r", encoding="utf-8-sig") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError as e:
            print(f"[ERROR] Lỗi JSON ở {path}: {e}")
            return default


def save_json_sync(filename: str, data) -> None:
    path = resolve_file_path(filename)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)


def is_valid_question(item) -> bool:
    if not isinstance(item, dict):
        return False
    q = item.get("question")
    opts = item.get("options")
    ans = item.get("answer")
    return (
        isinstance(q, str)
        and q.strip() != ""
        and isinstance(opts, list)
        and len(opts) >= 2
        and isinstance(ans, int)
        and 0 <= ans < len(opts)
    )


def load_questions() -> tuple[list[dict], bool]:
    raw_data = load_json_sync(QUESTIONS_FILE, None)
    if isinstance(raw_data, list):
        valid = [q for q in raw_data if is_valid_question(q)]
        if valid:
            if len(valid) < len(raw_data):
                print(
                    f"[WARN] Bỏ qua {len(raw_data) - len(valid)} câu hỏi sai cấu trúc trong {QUESTIONS_FILE}"
                )
            return valid, False
    print("[WARN] Dùng bộ câu hỏi dự phòng do questions.json thiếu/trống/lỗi JSON.")
    return DEFAULT_QUESTIONS, True


async def update_score(guild_id: int, user_id: int, delta: int) -> int:
    async with file_lock:
        scores = load_json_sync(SCORES_FILE, {})
        g_id = str(guild_id)
        u_id = str(user_id)

        scores.setdefault(g_id, {})
        new_score = scores[g_id].get(u_id, 0) + delta
        scores[g_id][u_id] = new_score
        save_json_sync(SCORES_FILE, scores)
        return new_score


class QuizView(discord.ui.View):
    def __init__(self, channel_id: int, guild_id: int, question_data: dict):
        super().__init__(timeout=300)
        self.channel_id = channel_id
        self.guild_id = guild_id
        self.question_data = question_data
        self.message: discord.Message | None = None
        self.answered = False
        self._lock = asyncio.Lock()

        labels = ["A", "B", "C", "D"]
        for i, option_text in enumerate(question_data["options"][:4]):
            btn = discord.ui.Button(
                label=f"{labels[i]}. {option_text}"[:80],
                style=discord.ButtonStyle.primary,
            )
            btn.callback = self.make_callback(i)
            self.add_item(btn)

    async def on_timeout(self) -> None:
        if self.answered:
            return
        for item in self.children:
            item.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass

    def make_callback(self, choice_index: int):
        async def callback(interaction: discord.Interaction):
            async with self._lock:
                if self.answered or not active_games.get(self.channel_id, False):
                    await interaction.response.send_message(
                        "Câu hỏi này đã kết thúc hoặc trò chơi đã dừng!", ephemeral=True
                    )
                    return
                self.answered = True

            for item in self.children:
                item.disabled = True
            try:
                target_msg = interaction.message or self.message
                if target_msg is not None:
                    await target_msg.edit(view=self)
            except discord.HTTPException:
                pass

            correct_index = self.question_data["answer"]
            correct_text = self.question_data["options"][correct_index]
            user = interaction.user

            if choice_index == correct_index:
                new_score = await update_score(self.guild_id, user.id, DIEM_CONG)
                msg = (
                    f"✅ {user.mention} trả lời **CHÍNH XÁC**! "
                    f"(+{DIEM_CONG} điểm | Tổng điểm: **{new_score}**)"
                )
            else:
                new_score = await update_score(self.guild_id, user.id, -DIEM_TRU)
                msg = (
                    f"❌ {user.mention} trả lời **SAI**! "
                    f"Đáp án đúng là: **{correct_text}** "
                    f"(-{DIEM_TRU} điểm | Tổng điểm: **{new_score}**)"
                )

            await interaction.response.send_message(msg)

            channel = interaction.channel
            if channel is None and self.message is not None:
                channel = self.message.channel

            async def _next_after_delay():
                try:
                    await asyncio.sleep(DELAY_NEXT)
                    if active_games.get(self.channel_id, False) and channel is not None:
                        await send_next_question(channel, self.channel_id, self.guild_id)
                except Exception as e:
                    print(f"[ERROR] Lỗi gửi câu hỏi tiếp theo: {e}")

            asyncio.create_task(_next_after_delay())

        return callback


def pick_question(channel_id: int, questions: list[dict]) -> dict:
    history = recent_questions.setdefault(channel_id, [])
    pool = [q for q in questions if q.get("question") not in history]
    if not pool:
        history.clear()
        pool = questions

    chosen = random.choice(pool)
    history.append(chosen["question"])
    max_history = max(1, len(questions) // 2)
    if len(history) > max_history:
        del history[:-max_history]
    return chosen


async def send_next_question(
    channel: discord.abc.Messageable,
    channel_id: int,
    guild_id: int,
    show_fallback_note: bool = False,
) -> None:
    questions, used_fallback = load_questions()
    q = pick_question(channel_id, questions)

    embed = discord.Embed(
        title="🎯 CÂU HỎI ĐỐ VUI",
        description=f"**{q['question']}**",
        color=discord.Color.blue(),
    )
    footer = f"Đúng +{DIEM_CONG} | Sai -{DIEM_TRU} | Dùng /dung để dừng chơi"
    if used_fallback or show_fallback_note:
        footer += " | Đang dùng bộ câu hỏi dự phòng (kiểm tra log JSON)"
    embed.set_footer(text=footer)

    view = QuizView(channel_id, guild_id, q)
    msg = await channel.send(embed=embed, view=view)
    view.message = msg


@bot.event
async def on_ready():
    questions, used_fallback = load_questions()
    print(f"Đã tải {len(questions)} câu hỏi (fallback={used_fallback})")
    print(f"Bot đã sẵn sàng với tên: {bot.user}")


@bot.event
async def on_command_error(ctx: commands.Context, error: commands.CommandError):
    if isinstance(error, commands.CommandNotFound):
        return
    raise error


@bot.tree.command(name="choi", description="Bắt đầu trò chơi đố vui")
async def choi(interaction: discord.Interaction):
    if interaction.guild_id is None or interaction.channel is None:
        await interaction.response.send_message(
            "Lệnh này chỉ dùng trong kênh máy chủ.", ephemeral=True
        )
        return

    channel_id = interaction.channel_id
    if active_games.get(channel_id, False):
        await interaction.response.send_message(
            "Trò chơi đang chạy ở kênh này rồi! Dùng `/dung` nếu muốn kết thúc.",
            ephemeral=True,
        )
        return

    active_games[channel_id] = True
    await interaction.response.send_message(
        "🚀 **Bắt đầu trò chơi đố vui!** Chúc các bạn chơi vui vẻ!"
    )
    try:
        await send_next_question(interaction.channel, channel_id, interaction.guild_id)
    except discord.Forbidden:
        active_games[channel_id] = False
        await interaction.followup.send(
            "❌ Bot thiếu quyền **Send Messages** hoặc **Embed Links** ở kênh này.",
            ephemeral=True,
        )
    except Exception as e:
        active_games[channel_id] = False
        print(f"[ERROR] /choi thất bại: {e}")
        await interaction.followup.send(
            f"❌ Có lỗi khi gửi câu hỏi: `{e}`", ephemeral=True
        )


@bot.tree.command(name="dung", description="Dừng trò chơi đố vui hiện tại")
async def dung(interaction: discord.Interaction):
    channel_id = interaction.channel_id
    if not active_games.get(channel_id, False):
        await interaction.response.send_message(
            "Hiện không có trò chơi nào đang chạy ở kênh này.", ephemeral=True
        )
        return

    active_games[channel_id] = False
    await interaction.response.send_message(
        "🛑 **Đã dừng trò chơi đố vui!** Dùng `/bxh` để xem bảng xếp hạng."
    )


@bot.tree.command(name="diem", description="Xem điểm đố vui của bạn hoặc người khác")
@app_commands.describe(nguoi_choi="Chọn người muốn xem điểm (để trống nếu xem của bạn)")
async def diem(interaction: discord.Interaction, nguoi_choi: discord.Member | None = None):
    if interaction.guild_id is None:
        await interaction.response.send_message(
            "Lệnh này chỉ dùng trong máy chủ.", ephemeral=True
        )
        return

    target = nguoi_choi or interaction.user
    scores = load_json_sync(SCORES_FILE, {})
    user_score = scores.get(str(interaction.guild_id), {}).get(str(target.id), 0)

    await interaction.response.send_message(
        f"📊 Điểm hiện tại của {target.mention}: **{user_score}** điểm."
    )


@bot.tree.command(name="bxh", description="Xem bảng xếp hạng Top 10 server")
async def bxh(interaction: discord.Interaction):
    if interaction.guild_id is None:
        await interaction.response.send_message(
            "Lệnh này chỉ dùng trong máy chủ.", ephemeral=True
        )
        return

    scores = load_json_sync(SCORES_FILE, {})
    guild_scores = scores.get(str(interaction.guild_id), {})

    if not guild_scores:
        await interaction.response.send_message(
            "Chưa có ai có điểm trong bảng xếp hạng!"
        )
        return

    sorted_scores = sorted(guild_scores.items(), key=lambda x: x[1], reverse=True)[:10]

    lines = []
    medals = ["🥇", "🥈", "🥉"]
    for idx, (user_id, score) in enumerate(sorted_scores):
        prefix = medals[idx] if idx < 3 else f"**#{idx + 1}**"
        lines.append(f"{prefix} <@{user_id}> — **{score}** điểm")

    embed = discord.Embed(
        title="🏆 BẢNG XẾP HẠNG ĐỐ VUI",
        description="\n".join(lines),
        color=discord.Color.gold(),
    )
    await interaction.response.send_message(embed=embed)


bot.run(TOKEN)
