import os
import random
import discord
from discord import app_commands

TOKEN = os.getenv("DISCORD_TOKEN")

QUESTIONS = [
    {
        "q": "Thủ đô của Việt Nam là gì?",
        "options": ["Hà Nội", "TP.HCM", "Đà Nẵng", "Huế"],
        "ans": "Hà Nội",
    },
    {
        "q": "Trái Đất là hành tinh thứ mấy tính từ Mặt Trời?",
        "options": ["1", "2", "3", "4"],
        "ans": "3",
    },
    {
        "q": "Số nguyên tố chẵn duy nhất là số nào?",
        "options": ["0", "2", "4", "6"],
        "ans": "2",
    },
]

scores = {}


class QuizView(discord.ui.View):
    def __init__(self, question_data: dict):
        super().__init__(timeout=30)
        self.correct_ans = question_data["ans"]
        self.answered_users = set()

        for opt in question_data["options"]:
            button = discord.ui.Button(label=opt, style=discord.ButtonStyle.secondary)
            button.callback = self.make_callback(opt)
            self.add_item(button)

    def make_callback(self, chosen: str):
        async def callback(interaction: discord.Interaction):
            uid = interaction.user.id
            if uid in self.answered_users:
                await interaction.response.send_message(
                    "Bạn đã trả lời câu này rồi!", ephemeral=True
                )
                return

            self.answered_users.add(uid)
            if chosen == self.correct_ans:
                scores[uid] = scores.get(uid, 0) + 1
                await interaction.response.send_message(
                    f"Chính xác! **{chosen}** (+1 điểm). Tổng: {scores[uid]}",
                    ephemeral=True,
                )
            else:
                await interaction.response.send_message(
                    f"Sai rồi! Đáp án đúng là **{self.correct_ans}**.",
                    ephemeral=True,
                )

        return callback


class QuizClient(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        await self.tree.sync()


client = QuizClient()


@client.tree.command(name="quiz", description="Bắt đầu một câu hỏi đố vui")
async def quiz(interaction: discord.Interaction):
    q = random.choice(QUESTIONS)
    view = QuizView(q)
    await interaction.response.send_message(f"**Câu hỏi:** {q['q']}", view=view)


@client.tree.command(name="diem", description="Xem bảng xếp hạng đố vui")
async def diem(interaction: discord.Interaction):
    if not scores:
        await interaction.response.send_message("Chưa có ai ghi điểm cả.")
        return

    ranking = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    lines = [
        f"{idx + 1}. <@{uid}>: **{pts}** điểm"
        for idx, (uid, pts) in enumerate(ranking[:10])
    ]
    await interaction.response.send_message("**Bảng xếp hạng:**\n" + "\n".join(lines))


if not TOKEN:
    raise RuntimeError("Thiếu biến môi trường DISCORD_TOKEN")

client.run(TOKEN)
