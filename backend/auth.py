from pydantic import BaseModel
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic_settings import BaseSettings, SettingsConfigDict
from supabase import create_client, Client

class Settings(BaseSettings):
    OPENAI_API_KEY: str
    SUPABASE_URL: str
    SUPABASE_ANON_KEY: str
    SUPABASE_SERVICE_ROLE_KEY: str

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()

# Инициализируем официальный клиент Supabase
supabase: Client = create_client(settings.SUPABASE_URL, settings.SUPABASE_ANON_KEY)

security = HTTPBearer()

class StudentUser(BaseModel):
    id: str
    email: str | None = None

async def get_current_student(credentials: HTTPAuthorizationCredentials = Depends(security)) -> StudentUser:
    token = credentials.credentials
    
    try:
        # Перекладываем валидацию на GoTrue-клиент Supabase.
        # Он сам знает, как проверить и старый, и новый формат подписей (HS256/ES256)
        user_response = supabase.auth.get_user(token)
        user = user_response.user

        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Не удалось получить пользователя из Supabase.",
            )

        return StudentUser(id=user.id, email=user.email)

    except Exception as e:
        # Любые проблемы с токеном (истек, неверная подпись, изменен) отловятся здесь
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Невалидный токен авторизации или сессия истекла. Ошибка: {str(e)}"
        )