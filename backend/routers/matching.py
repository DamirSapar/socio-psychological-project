import traceback
from fastapi import APIRouter, Depends, HTTPException
from auth import settings, get_current_student, StudentUser
from supabase import create_client

supabase = create_client(settings.SUPABASE_URL, settings.SUPABASE_SERVICE_ROLE_KEY)
router = APIRouter(prefix="/api/v1/matching", tags=["🤝 Matching"])

@router.get("/match")
async def match_partner(limit: int = 5, threshold: float = 0.3, current_student: StudentUser = Depends(get_current_student)):
    """Подобрать похожих по интересам студентов с помощью pgvector функции match_users."""
    try:
        # 1. Безопасно получаем профиль текущего студента
        profile_response = supabase.table("profiles").select("embedding").eq("id", current_student.id).execute()
        
        if not profile_response or not getattr(profile_response, "data", None) or len(profile_response.data) == 0:
            raise HTTPException(status_code=400, detail="Ваш профиль не найден. Сначала создайте его.")
            
        current_profile = profile_response.data[0]
        user_embedding = current_profile.get("embedding")
        
        if not user_embedding:
            raise HTTPException(
                status_code=400, 
                detail="У вашего профиля отсутствует вектор интересов (embedding). Обновите профиль, чтобы сгенерировать его."
            )
            
        # 2. Вызываем RPC функцию в базе данных
        match_response = supabase.rpc("match_users", {
            "query_embedding": user_embedding,
            "match_threshold": threshold,
            "match_count": limit,
            "exclude_user_id": current_student.id
        }).execute()

        if not match_response or not hasattr(match_response, "data"):
            raise HTTPException(status_code=500, detail="База данных вернула пустой ответ при поиске мэтчей.")

        matches = match_response.data or []
        
        return {
            "status": "success",
            "count": len(matches),
            "matches": matches
        }
        
    except HTTPException as he:
        raise he
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Ошибка подбора партнеров: {str(e)}")