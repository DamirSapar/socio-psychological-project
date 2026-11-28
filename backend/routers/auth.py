import traceback
from typing import List  # Добавлено для типизации списка
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field  # Добавлено для валидации запроса
from auth import settings, get_current_student, StudentUser
from supabase import create_client

# Инициализируем клиент (через service_role для обхода ограничений RLS при чтении справочников)
supabase = create_client(settings.SUPABASE_URL, settings.SUPABASE_SERVICE_ROLE_KEY)

router = APIRouter(prefix="/api/v1/auth", tags=["👤 Authentication"])


# --- Схемы валидации данных (Pydantic models) ---

class UpdateTopicsRequest(BaseModel):
    topic_ids: List[int] = Field(..., description="Список ID тем, выбранных студентом")


# --- Эндпоинты ---

@router.get("/topics")
async def get_student_topics(current_student: StudentUser = Depends(get_current_student)):
    """
    Проверить статус авторизации студента и получить полный список 
    доступных академических и социально-психологических тегов (topics).
    """
    try:
        # Изменили обратно на "*" после обновления структуры таблицы в Supabase
        response = supabase.table("topics").select("*").execute()
        
        if not response or not getattr(response, "data", None):
            return {
                "status": "success",
                "student_id": current_student.id,
                "message": "Список общих тем пуст или таблица не заполнена.",
                "topics": []
            }
            
        return {
            "status": "success",
            "student_id": current_student.id,
            "count": len(response.data),
            "topics": response.data
        }
        
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(
            status_code=500, 
            detail=f"Ошибка при получении списка тем: {str(e)}"
        )


@router.post("/topics")
async def update_student_topics(
    payload: UpdateTopicsRequest, 
    current_student: StudentUser = Depends(get_current_student)
):
    """
    Сохранить или обновить набор тем (интересов) текущего студента.
    Автоматически перезаписывает старый выбор новыми ID.
    """
    try:
        # 1. Проверяем, что переданные ID вообще существуют в таблице topics
        if payload.topic_ids:
            existing_topics = supabase.table("topics").select("id").in_("id", payload.topic_ids).execute()
            existing_ids = {t["id"] for t in (existing_topics.data or [])}
            
            # Если пользователь прислал ID, которых нет в справочнике
            invalid_ids = [tid for tid in payload.topic_ids if tid not in existing_ids]
            if invalid_ids:
                raise HTTPException(
                    status_code=400, 
                    detail=f"Следующие ID тем не существуют в базе: {invalid_ids}"
                )

        # 2. Удаляем старые привязки студента из user_topics (каскадное обновление)
        supabase.table("user_topics").delete().eq("user_id", current_student.id).execute()

        # 3. Если список не пустой, записываем новые привязки
        if payload.topic_ids:
            insert_data = [
                {"user_id": current_student.id, "topic_id": topic_id}
                for topic_id in payload.topic_ids
            ]
            supabase.table("user_topics").insert(insert_data).execute()

        return {
            "status": "success",
            "message": "Интересы профиля успешно обновлены.",
            "updated_count": len(payload.topic_ids)
        }

    except HTTPException as he:
        raise he
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(
            status_code=500, 
            detail=f"Ошибка при сохранении тем пользователя: {str(e)}"
        )