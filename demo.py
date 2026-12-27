# from openai import OpenAI
#
# response = OpenAI.images.generate(
#     prompt="Duck with glasses",
#     n=1,
#     size="1024x1024"
# )
#
# print(response)

import os

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

openai = OpenAI(
    api_key=os.getenv("OPENAI_API_SECRET_KEY")
)

user_input = "Cat laying with dog"

response = openai.images.generate(
    prompt=user_input,
    n=1,
    size="512x512"
)

image_url = response.data[0].url
print(image_url)
