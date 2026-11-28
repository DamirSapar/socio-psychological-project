from supabase import create_client

SUPABASE_URL = "https://sdyjkjnyyeacypopvhfp.supabase.co"
SUPABASE_ANON_KEY = "sb_publishable_qcSH9i-VgHPbpl5n3Z9eDg_y2mfZhkB"

supabase = create_client(SUPABASE_URL, SUPABASE_ANON_KEY)

# 1. Если пользователя еще нет, сначала регистрируем его:
# res = supabase.auth.sign_up({"email": "student@example.com", "password": "super-password123"})

# 2. Логинимся:
session = supabase.auth.sign_in_with_password({
    "email": "test@example.com", 
    "password": "12345678"
})

print("--- ТВОЙ JWT ТОКЕН ДЛЯ SWAGGER ---")
print(session.session.access_token)