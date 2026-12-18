import asyncio
import json
import os
import random
import re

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


def get_discord_token() -> str:
    raw = (
        os.getenv("DISCORD_TOKEN")
        or os.getenv("BOT_TOKEN")
        or os.getenv("TOKEN")
        or ""
    )
    token = raw.strip().strip('"').strip("'")
    if not token or re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", token) is None:
        raise RuntimeError(
            "Token Discord không hợp lệ hoặc đang trống! "
            "Hãy mở Render -> Environment, đặt DISCORD_TOKEN là Bot Token thật "
            "(Discord Developer Portal -> Bot -> Reset Token), rồi Save Changes và deploy lại."
        )
    return token


TOKEN = get_discord_token()

intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)

# Lưu trạng thái game đang chạy theo từng kênh {channel_id: bool}
active_games: dict[int, bool] = {}
# Lưu lịch sử câu hỏi gần nhất theo kênh để hạn chế lặp liên tục
recent_questions: dict[int, list[str]] = {}
webserver_started = False


# Server HTTP mini để Render Web Service nhận open port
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


# Hàm đọc/ghi file JSON
def load_json(filename: str, default):
    if not os.path.exists(filename):
        return default
    with open(filename, "r", encoding="utf-8") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError:
            return default


def save_json(filename: str, data) -> None:
    with open(filename, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)


def update_score(guild_id: int, user_id: int, delta: int) -> int:
    scores = load_json(SCORES_FILE, {})
    g_id = str(guild_id)
    u_id = str(user_id)

    if g_id not in scores:
        scores[g_id] = {}

    current = scores[g_id].get(u_id, 0)
    new_score = current + delta  # Cho phép điểm âm
    scores[g_id][u_id] = new_score
    save_json(SCORES_FILE, scores)
    return new_score


# Giao diện nút bấm A, B, C, D
class QuizView(discord.ui.View):
    def __init__(self, channel_id: int, question_data: dict):
        super().__init__(timeout=None)
        self.channel_id = channel_id
        self.question_data = question_data
        self.answered = False

        labels = ["A", "B", "C", "D"]
        for i, option_text in enumerate(question_data["options"]):
            btn = discord.ui.Button(
                label=f"{labels[i]}. {option_text}",
                style=discord.ButtonStyle.primary,
                custom_id=f"quiz_{i}",
            )
            btn.callback = self.make_callback(i)
            self.add_item(btn)

    def make_callback(self, choice_index: int):
        async def callback(interaction: discord.Interaction):
            if self.answered or not active_games.get(self.channel_id, False):
                await interaction.response.send_message(
                    "Câu hỏi này đã kết thúc hoặc trò chơi đã dừng!", ephemeral=True
                )
                return

            self.answered = True
            for item in self.children:
                item.disabled = True
            await interaction.message.edit(view=self)

            correct_index = self.question_data["answer"]
            correct_text = self.question_data["options"][correct_index]
            user = interaction.user

            if choice_index == correct_index:
                new_score = update_score(interaction.guild_id, user.id, DIEM_CONG)
                msg = (
                    f"✅ {user.mention} trả lời **CHÍNH XÁC**! "
                    f"(+{DIEM_CONG} điểm | Tổng điểm: **{new_score}**)"
                )
            else:
                new_score = update_score(interaction.guild_id, user.id, -DIEM_TRU)
                msg = (
                    f"❌ {user.mention} trả lời **SAI**! "
                    f"Đáp án đúng là: **{correct_text}** "
                    f"(-{DIEM_TRU} điểm | Tổng điểm: **{new_score}**)"
                )

            await interaction.response.send_message(msg, delete_after=DELAY_NEXT + 1)

            await asyncio.sleep(DELAY_NEXT)
            if active_games.get(self.channel_id, False):
                await send_next_question(interaction.channel)

        return callback


def pick_question(channel_id: int, questions: list[dict]) -> dict:
    history = recent_questions.setdefault(channel_id, [])
    pool = [q for q in questions if q.get("question") not in history]
    if not pool:
        history.clear()
        pool = questions

    chosen = random.choice(pool)
    history.append(chosen.get("question", ""))
    max_history = max(1, len(questions) // 2)
    if len(history) > max_history:
        del history[:-max_history]
    return chosen


async def send_next_question(channel: discord.abc.Messageable) -> None:
    questions = load_json(QUESTIONS_FILE, [])
    if not questions:
        active_games[channel.id] = False
        await channel.send("⚠️ Kho câu hỏi (`questions.json`) đang trống! Hãy thêm câu hỏi.")
        return

    q = pick_question(channel.id, questions)
    embed = discord.Embed(
        title="🎯 CÂU HỎI ĐỐ VUI",
        description=f"**{q['question']}**",
        color=discord.Color.blue(),
    )
    embed.set_footer(text=f"Đúng +{DIEM_CONG} | Sai -{DIEM_TRU} | Dùng /dung để dừng chơi")

    view = QuizView(channel.id, q)
    await channel.send(embed=embed, view=view)


@bot.event
async def on_ready():
    global webserver_started
    if not webserver_started:
        webserver_started = True
        asyncio.create_task(start_webserver())

    await bot.tree.sync()
    print(f"Bot đã sẵn sàng với tên: {bot.user}")


@bot.tree.command(name="choi", description="Bắt đầu trò chơi đố vui")
async def choi(interaction: discord.Interaction):
    channel_id = interaction.channel_id
    if active_games.get(channel_id, False):
        await interaction.response.send_message(
            "Trò chơi đang chạy ở kênh này rồi! Dùng `/dung` nếu muốn kết thúc.", ephemeral=True
        )
        return

    active_games[channel_id] = True
    await interaction.response.send_message("🚀 **Bắt đầu trò chơi đố vui!** Chúc các bạn chơi vui vẻ!")
    await send_next_question(interaction.channel)


@bot.tree.command(name="dung", description="Dừng trò chơi đố vui hiện tại")
async def dung(interaction: discord.Interaction):
    channel_id = interaction.channel_id
    if not active_games.get(channel_id, False):
        await interaction.response.send_message("Hiện không có trò chơi nào đang chạy ở kênh này.", ephemeral=True)
        return

    active_games[channel_id] = False
    await interaction.response.send_message("🛑 **Đã dừng trò chơi đố vui!** Dùng `/bxh` để xem bảng xếp hạng.")


@bot.tree.command(name="diem", description="Xem điểm đố vui của bạn hoặc người khác")
@app_commands.describe(nguoi_choi="Chọn người muốn xem điểm (để trống nếu xem của bạn)")
async def diem(interaction: discord.Interaction, nguoi_choi: discord.Member = None):
    target = nguoi_choi or interaction.user
    scores = load_json(SCORES_FILE, {})
    user_score = scores.get(str(interaction.guild_id), {}).get(str(target.id), 0)

    await interaction.response.send_message(f"📊 Điểm hiện tại của {target.mention}: **{user_score}** điểm.")


@bot.tree.command(name="bxh", description="Xem bảng xếp hạng Top 10 server")
async def bxh(interaction: discord.Interaction):
    scores = load_json(SCORES_FILE, {})
    guild_scores = scores.get(str(interaction.guild_id), {})

    if not guild_scores:
        await interaction.response.send_message("Chưa có ai có điểm trong bảng xếp hạng!")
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
