from supabase import create_client

SUPABASE_URL = "https://sdyjkjnyyeacypopvhfp.supabase.co"
SUPABASE_ANON_KEY = "sb_publishable_qcSH9i-VgHPbpl5n3Z9eDg_y2mfZhkB"

supabase = create_client(SUPABASE_URL, SUPABASE_ANON_KEY)

# Укажи email и пароль, которые ты задал в панели Supabase
EMAIL = "alex_manual@example.com" 
PASSWORD = "alex123456"

try:
    session = supabase.auth.sign_in_with_password({"email": EMAIL, "password": PASSWORD})
    print("\n--- ТОКЕН АЛЕКСА ДЛЯ SWAGGER ---")
    print(session.session.access_token)
except Exception as e:
    print("Ошибка логина:", e)