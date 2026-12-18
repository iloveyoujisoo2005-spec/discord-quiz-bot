import discord
from discord import app_commands
from discord.ext import commands
import asyncio
import random
import os
from aiohttp import web

# Định nghĩa bot với intents cần thiết
intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)

# Danh sách câu hỏi đố vui mẫu (Bạn có thể thêm nhiều câu hỏi tùy ý ở đây)
# Format: {"question": "Câu hỏi?", "options": ["A", "B", "C", "D"], "answer": "Đáp án đúng (A/B/C/D)"}
QUIZ_BANK = [
    {
        "question": "Con gì đập thì sống, không đập thì chết?",
        "options": ["Con tim", "Con muỗi", "Con cá", "Con gà"],
        "answer": "Con tim"
    },
    {
        "question": "Thủ đô của Việt Nam là thành phố nào?",
        "options": ["TP. Hồ Chí Minh", "Hà Nội", "Đà Nẵng", "Huế"],
        "answer": "Hà Nội"
    },
    {
        "question": "Trái Đất quay quanh mặt trời mất bao nhiêu ngày?",
        "options": ["365 ngày", "30 ngày", "366 ngày", "24 ngày"],
        "answer": "365 ngày"
    },
    {
        "question": "Có bao nhiêu chữ C trong câu sau: 'Cơm, canh, cá, món nào cũng ngon'?",
        "options": ["3 chữ", "4 chữ", "5 chữ", "2 chữ"],
        "answer": "3 chữ"
    },
    {
        "question": "Nước nào có diện tích lớn nhất thế giới?",
        "options": ["Trung Quốc", "Mỹ", "Nga", "Canada"],
        "answer": "Nga"
    },
    {
        "question": "Cái gì người mua biết, người bán biết, người xài không bao giờ biết?",
        "options": ["Quan tài", "Quần áo", "Xe máy", "Đồng hồ"],
        "answer": "Quan tài"
    },
    {
        "question": "Bánh mì kẹp gì nổi tiếng nhất Việt Nam khi ra thế giới?",
        "options": ["Bánh mì thịt", "Bánh mì pate", "Bánh mì chả", "Bánh mì Việt Nam"],
        "answer": "Bánh mì Việt Nam"
    }
]

# Lưu trữ điểm người chơi: {user_id: score} (cho phép điểm âm)
scores = {}

# Lưu trữ trạng thái chơi của từng người: {user_id: {active: bool, task: Task}}
active_sessions = {}

class QuizView(discord.ui.View):
    def __init__(self, user: discord.User, question_data: dict, timeout=20):
        super().__init__(timeout=timeout)
        self.user = user
        self.question_data = question_data
        self.answered = False
        self.chosen_answer = None

        # Tạo nút cho từng đáp án
        for option in question_data["options"]:
            button = discord.ui.Button(label=option, style=discord.ButtonStyle.primary, custom_id=option)
            button.callback = self.button_callback
            self.add_item(button)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        # Chỉ người bắt đầu câu đố mới được bấm nút
        if interaction.user.id != self.user.id:
            await interaction.response.send_message("❌ Đây không phải là lượt chơi của bạn!", ephemeral=True)
            return False
        return True

    async def button_callback(self, interaction: discord.Interaction):
        self.answered = True
        self.chosen_answer = interaction.custom_id
        self.stop()
        await interaction.response.defer()

@bot.event
async def on_ready():
    print(f"🤖 Bot {bot.user.name} đã sẵn sàng hoạt động!")
    try:
        synced = await bot.tree.sync()
        print(f"✅ Đã đồng bộ {len(synced)} lệnh Slash thành công!")
    except Exception as e:
        print(f"❌ Lỗi đồng bộ lệnh: {e}")

# Hàm chạy vòng lặp câu đố liên tục cho người chơi
async def quiz_loop(interaction: discord.Interaction, user_id: int):
    user = interaction.user
    channel = interaction.channel

    while active_sessions.get(user_id, {}).get("active", False):
        # Chọn ngẫu nhiên câu hỏi
        q_data = random.choice(QUIZ_BANK)
        
        embed = discord.Embed(
            title="🧠 CÂU HỎI ĐỐ VUI!",
            description=f"**{q_data['question']}**\n\n*Bạn có 20 giây để trả lời bằng cách nhấn nút dưới đây:*",
            color=discord.Color.blue()
        )
        embed.set_footer(text=f"Người chơi: {user.display_name} | Điểm hiện tại: {scores.get(user_id, 0)}đ")

        view = QuizView(user, q_data, timeout=20)
        
        # Gửi câu hỏi
        msg = await channel.send(embed=embed, view=view)

        # Đợi người chơi trả lời hoặc hết giờ
        await view.wait()

        # Kiểm tra xem người chơi đã dừng game trong lúc đang chờ hay chưa
        if not active_sessions.get(user_id, {}).get("active", False):
            break

        # Khởi tạo điểm nếu chưa có
        if user_id not in scores:
            scores[user_id] = 0

        # Vô hiệu hóa tất cả các nút sau khi trả lời/hết giờ
        for item in view.children:
            item.disabled = True

        if view.answered:
            if view.chosen_answer == q_data["answer"]:
                scores[user_id] += 10
                result_text = f"✅ **Đúng rồi!** 🎉\nBạn được **+10 điểm**.\nĐiểm hiện tại: **{scores[user_id]} điểm**."
                embed_color = discord.Color.green()
            else:
                scores[user_id] -= 5
                result_text = f"❌ **Sai rồi!** 😢\nĐáp án đúng là: **{q_data['answer']}**.\nBạn bị **-5 điểm**.\nĐiểm hiện tại: **{scores[user_id]} điểm**."
                embed_color = discord.Color.red()
        else:
            scores[user_id] -= 5
            result_text = f"⏰ **Hết giờ rồi!** ⏳\nĐáp án đúng là: **{q_data['answer']}**.\nBạn bị **-5 điểm** vì không trả lời.\nĐiểm hiện tại: **{scores[user_id]} điểm**."
            embed_color = discord.Color.orange()

        # Cập nhật kết quả vào tin nhắn cũ
        result_embed = discord.Embed(
            title="💡 KẾT QUẢ",
            description=result_text,
            color=embed_color
        )
        await msg.edit(embed=result_embed, view=view)

        # Chờ 3 giây thông báo trước khi qua câu tiếp theo
        await asyncio.sleep(3)

        # Xóa tin nhắn cũ để kênh không bị ngập tin nhắn (tùy chọn)
        try:
            await msg.delete()
        except Exception:
            pass

        # Chờ thêm 1 giây chuẩn bị câu mới
        await asyncio.sleep(1)

# LỆNH /choi
@bot.tree.command(name="choi", description="Bắt đầu chơi đố vui liên tục!")
async def choi(interaction: discord.Interaction):
    user_id = interaction.user.id
    
    if active_sessions.get(user_id, {}).get("active", False):
        await interaction.response.send_message("⚠️ Bạn đang trong một lượt chơi rồi! Gõ `/dung` nếu muốn dừng.", ephemeral=True)
        return

    await interaction.response.send_message("🎮 **Bắt đầu trò chơi đố vui!** Câu hỏi đầu tiên sẽ xuất hiện ngay sau đây...", ephemeral=True)
    
    # Kích hoạt session và chạy loop bất đồng bộ
    active_sessions[user_id] = {
        "active": True,
        "task": asyncio.create_task(quiz_loop(interaction, user_id))
    }

# LỆNH /dung
@bot.tree.command(name="dung", description="Dừng chơi đố vui")
async def dung(interaction: discord.Interaction):
    user_id = interaction.user.id

    if not active_sessions.get(user_id, {}).get("active", False):
        await interaction.response.send_message("⚠️ Bạn hiện tại không tham gia lượt chơi nào cả!", ephemeral=True)
        return

    # Tắt cờ hoạt động và hủy task loop
    active_sessions[user_id]["active"] = False
    task = active_sessions[user_id].get("task")
    if task:
        task.cancel()
    
    current_score = scores.get(user_id, 0)
    await interaction.response.send_message(f"⏹️ **Bạn đã dừng chơi!**\nTổng điểm của bạn: **{current_score} điểm**.", ephemeral=False)

# LỆNH /diem
@bot.tree.command(name="diem", description="Xem điểm số hiện tại của bạn")
async def diem(interaction: discord.Interaction):
    user_id = interaction.user.id
    score = scores.get(user_id, 0)
    await interaction.response.send_message(f"📊 {interaction.user.mention}, bạn đang có: **{score} điểm**.", ephemeral=False)

# LỆNH /bxh
@bot.tree.command(name="bxh", description="Xem bảng xếp hạng điểm số cao nhất server")
async def bxh(interaction: discord.Interaction):
    if not scores:
        await interaction.response.send_message("📉 Hiện tại chưa có ai có điểm trên bảng xếp hạng!", ephemeral=False)
        return

    # Sắp xếp người chơi theo điểm giảm dần
    sorted_scores = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    
    embed = discord.Embed(
        title="🏆 BẢNG XẾP HẠNG ĐỐ VUI 🏆",
        color=discord.Color.gold()
    )

    leaderboard_text = ""
    medals = ["🥇", "🥈", "🥉"]
    
    for rank, (uid, score) in enumerate(sorted_scores[:10], start=1):
        user = bot.get_user(uid)
        username = user.display_name if user else f"Người chơi {uid}"
        medal = medals[rank-1] if rank <= 3 else f"**#{rank}**"
        leaderboard_text += f"{medal} {username} — **{score}đ**\n"

    embed.description = leaderboard_text
    await interaction.response.send_message(embed=async def _start_web_server():
    app = web.Application()
    app.router.add_get("/", lambda req: web.Response(text="OK"))
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    await web.TCPSite(runner, "0.0.0.0", port).start()

_old_setup_hook = bot.setup_hook
async def _setup_hook():
    await _old_setup_hook()
    await _start_web_server()
bot.setup_hook = _setup_hook

token = os.getenv("DISCORD_TOKEN")
if not token:
    raise RuntimeError("Thiếu biến môi trường DISCORD_TOKEN")
bot.run(token)
