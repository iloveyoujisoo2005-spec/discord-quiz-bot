import discord
from discord.ext import commands
from discord import app_commands
import random
import asyncio
import json
import os

# ==================== CẤU HÌNH ====================
# Lấy Token từ biến môi trường (nên dùng khi host trên Render/Railway/Koyeb)
# Hoặc thay trực tiếp: TOKEN = "TOKEN_CUA_BAN_O_DAY" (nhưng KHÔNG nên push token lên GitHub công khai)
TOKEN = os.getenv("DISCORD_TOKEN", "DÁN_TOKEN_BOT_CỦA_BẠN_VÀO_ĐÂY")

SCORE_FILE = "scores.json"
CONG_DIEM = 10   # Trả lời đúng +10 điểm
TRU_DIEM = 5     # Trả lời sai -5 điểm (có thể bị điểm âm)

# ==================== NGÂN HÀNG CÂU HỎI ====================
# Bạn có thể tự thêm bao nhiêu câu hỏi tùy thích vào đây
QUESTIONS = [
    {
        "q": "Thủ đô của Việt Nam là gì?",
        "options": ["TP. Hồ Chí Minh", "Hà Nội", "Đà Nẵng", "Huế"],
        "answer": 1  # Vị trí đáp án đúng tính từ 0 (0=A, 1=B, 2=C, 3=D)
    },
    {
        "q": "Sông nào dài nhất Việt Nam?",
        "options": ["Sông Hồng", "Sông Đà", "Sông Mê Kông", "Sông Đồng Nai"],
        "answer": 2
    },
    {
        "q": "1 + 1 x 0 = ?",
        "options": ["0", "1", "2", "10"],
        "answer": 1
    },
    {
        "q": "Quốc gia nào có diện tích lớn nhất thế giới?",
        "options": ["Mỹ", "Trung Quốc", "Canada", "Nga"],
        "answer": 3
    },
    {
        "q": "Đỉnh núi nào cao nhất Đông Dương?",
        "options": ["Fansipan", "Pu Ta Leng", "Bà Đen", "Langbiang"],
        "answer": 0
    },
    {
        "q": "Màu nào KHÔNG có trong cầu vồng?",
        "options": ["Chàm", "Hồng", "Vàng", "Tím"],
        "answer": 1
    }
]

# ==================== LƯU & ĐỌC ĐIỂM ====================
def load_scores():
    if os.path.exists(SCORE_FILE):
        with open(SCORE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def save_scores(scores):
    with open(SCORE_FILE, "w", encoding="utf-8") as f:
        json.dump(scores, f, ensure_ascii=False, indent=4)

scores = load_scores()
active_games = set()  # Lưu danh sách channel_id đang mở game

# ==================== KHỞI TẠO BOT ====================
intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    await bot.tree.sync()
    print(f"✅ Bot đã sẵn sàng với tên: {bot.user}")

# ==================== GIAO DIỆN NÚT BẤM TRẢ LỜI ====================
class QuizView(discord.ui.View):
    def __init__(self, channel_id, question_data):
        super().__init__(timeout=None)
        self.channel_id = channel_id
        self.question_data = question_data
        self.answered = False

        labels = ["A", "B", "C", "D"]
        for i, option in enumerate(question_data["options"]):
            btn = discord.ui.Button(
                label=f"{labels[i]}. {option}",
                style=discord.ButtonStyle.primary,
                custom_id=f"ans_{i}"
            )
            btn.callback = self.make_callback(i)
            self.add_item(btn)

    def make_callback(self, choice_index):
        async def callback(interaction: discord.Interaction):
            # Nếu trò chơi đã bị dừng hoặc câu này đã có người trả lời
            if self.channel_id not in active_games:
                await interaction.response.send_message("Trò chơi đã kết thúc rồi!", ephemeral=True, delete_after=3)
                return
            if self.answered:
                await interaction.response.send_message("Câu hỏi này đã có người trả lời rồi!", ephemeral=True, delete_after=3)
                return

            self.answered = True
            # Vô hiệu hóa tất cả nút sau khi đã có người trả lời
            for child in self.children:
                child.disabled = True
            await interaction.message.edit(view=self)

            user_id = str(interaction.user.id)
            if user_id not in scores:
                scores[user_id] = 0

            correct_index = self.question_data["answer"]
            correct_text = self.question_data["options"][correct_index]

            if choice_index == correct_index:
                scores[user_id] += CONG_DIEM
                save_scores(scores)
                msg = (
                    f"🎉 **Chính xác!** {interaction.user.mention} được **+{CONG_DIEM} điểm**.\n"
                    f"Tổng điểm hiện tại: **{scores[user_id]} điểm**"
                )
            else:
                scores[user_id] -= TRU_DIEM
                save_scores(scores)
                msg = (
                    f"❌ **Sai rồi!** {interaction.user.mention} bị **-{TRU_DIEM} điểm**.\n"
                    f"Đáp án đúng là: **{correct_text}**\n"
                    f"Tổng điểm hiện tại: **{scores[user_id]} điểm**"
                )

            # Thông báo kết quả và tự động xóa sau 4 giây (delete_after=4)
            await interaction.response.send_message(msg, delete_after=4)

            # Chờ 4 giây rồi tự động hỏi câu tiếp theo nếu chưa gõ /dung
            await asyncio.sleep(4)
            if self.channel_id in active_games:
                await send_next_question(interaction.channel)

        return callback

async def send_next_question(channel):
    if channel.id not in active_games:
        return
    q_data = random.choice(QUESTIONS)
    embed = discord.Embed(
        title="🧠 CÂU HỎI ĐỐ VUI",
        description=f"**{q_data['q']}**",
        color=discord.Color.blue()
    )
    embed.set_footer(text=f"Đúng: +{CONG_DIEM}đ | Sai: -{TRU_DIEM}đ | Gõ /dung để kết thúc")
    view = QuizView(channel.id, q_data)
    await channel.send(embed=embed, view=view)

# ==================== CÁC LỆNH SLASH COMMAND ====================
@bot.tree.command(name="choi", description="Bắt đầu trò chơi đố vui")
async def choi(interaction: discord.Interaction):
    channel_id = interaction.channel.id
    if channel_id in active_games:
        await interaction.response.send_message("⚠️ Trò chơi đang diễn ra ở kênh này rồi!", ephemeral=True)
        return

    active_games.add(channel_id)
    await interaction.response.send_message("🎮 **Bắt đầu trò chơi đố vui!** Chuẩn bị trả lời nhé...")
    await send_next_question(interaction.channel)

@bot.tree.command(name="dung", description="Dừng trò chơi đố vui")
async def dung(interaction: discord.Interaction):
    channel_id = interaction.channel.id
    if channel_id not in active_games:
        await interaction.response.send_message("Hiện không có trò chơi nào đang chạy ở kênh này.", ephemeral=True)
        return

    active_games.remove(channel_id)
    await interaction.response.send_message("🛑 **Đã dừng trò chơi đố vui!** Cảm ơn mọi người đã tham gia.")

@bot.tree.command(name="diem", description="Xem điểm hiện tại của bạn")
async def diem(interaction: discord.Interaction):
    user_id = str(interaction.user.id)
    user_score = scores.get(user_id, 0)
    await interaction.response.send_message(
        f"📊 Điểm hiện tại của {interaction.user.mention} là: **{user_score} điểm**",
        ephemeral=False
    )

@bot.tree.command(name="bxh", description="Xem bảng xếp hạng điểm cao nhất")
async def bxh(interaction: discord.Interaction):
    if not scores:
        await interaction.response.send_message("Chưa có ai ghi điểm cả! Gõ `/choi` để bắt đầu nhé.")
        return

    # Sắp xếp từ cao xuống thấp, lấy top 10
    sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:10]
    
    description = ""
    medals = ["🥇", "🥈", "🥉"]
    for i, (user_id, score) in enumerate(sorted_scores):
        prefix = medals[i] if i < 3 else f"**#{i+1}**"
        description += f"{prefix} <@{user_id}>: **{score} điểm**\n"

    embed = discord.Embed(
        title="🏆 BẢNG XẾP HẠNG ĐỐ VUI",
        description=description,
        color=discord.Color.gold()
    )
    await interaction.response.send_message(embed=embed)

# ==================== CHẠY BOT ====================
bot.run(TOKEN)
