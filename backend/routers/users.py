import traceback
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import List
from openai import OpenAI
from auth import settings, get_current_student, StudentUser
from supabase import create_client

openai_client = OpenAI(api_key=settings.OPENAI_API_KEY)
supabase = create_client(settings.SUPABASE_URL, settings.SUPABASE_SERVICE_ROLE_KEY)
router = APIRouter(prefix="/api/v1/users", tags=["✏️ Users & Profiles"])

class ProfileUpdate(BaseModel):
    age: int
    bio: str
    topics: List[str]

def get_embedding(text: str) -> List[float]:
    response = openai_client.embeddings.create(input=text, model="text-embedding-3-small")
    return response.data[0].embedding


@router.get("/profile")
async def get_my_profile(current_student: StudentUser = Depends(get_current_student)):
    """
    Получить профиль текущего студента вместе со списком выбранных им интересов (топиков).
    """
    try:
        # Тянем профиль и связку с текстовыми темами
        response = supabase.table("profiles") \
            .select("id, age, bio, user_topics(topics(id, name, category))") \
            .eq("id", current_student.id) \
            .maybe_single() \
            .execute()

        if not response or not response.data:
            raise HTTPException(
                status_code=404, 
                detail="Профиль студента не найден в базе данных."
            )

        profile_data = response.data

        # Достаем темы из вложенной структуры и делаем плоский список
        raw_user_topics = profile_data.pop("user_topics", [])
        formatted_topics = [item["topics"] for item in raw_user_topics if item.get("topics")]

        profile_data["selected_topics"] = formatted_topics

        return {
            "status": "success",
            "data": profile_data
        }

    except HTTPException as he:
        raise he
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(
            status_code=500, 
            detail=f"Ошибка при получении профиля: {str(e)}"
        )


@router.post("/profile/update")
async def update_profile(data: ProfileUpdate, current_student: StudentUser = Depends(get_current_student)):
    """Обновить профиль студента (био, возраст, топики) и пересчитать вектор интересов."""
    topics_str = ", ".join(data.topics)
    text_portrait = f"Возраст: {data.age}. О себе: {data.bio}. Интересы и изучаемые темы: {topics_str}."
    vector = get_embedding(text_portrait)

    try:
        supabase.table("profiles").update({
            "age": data.age,
            "bio": data.bio,
            "embedding": vector
        }).eq("id", current_student.id).execute()
        return {"status": "success", "message": "Профиль и вектор мэтчинга обновлены!"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))