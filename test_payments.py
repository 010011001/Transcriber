import asyncio
from app.services.auth_service import create_access_token
from app.services.user_service import create_user, get_user_by_email, get_user_profile

async def main():
    email = "testpay@example.com"
    user = get_user_by_email(email)
    if not user:
        user = create_user(email, "password", "Test Pay")
    token = create_access_token({"sub": user["id"]})
    print(f"TOKEN={token}")

asyncio.run(main())
