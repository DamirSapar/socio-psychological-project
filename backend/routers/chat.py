import json
from fastapi import APIRouter, Depends, HTTPException
from sse_starlette.sse import EventSourceResponse
from pydantic import BaseModel
from langchain_core.messages import HumanMessage, AIMessage

# Импортируем общие ресурсы (клиенты вынеси в отдельный инициализатор или бери из auth)
from auth import settings, get_current_student, StudentUser
# Для простоты примера используем глобальное создание клиентов (лучше вынести в database.py)
from supabase import create_client
from agents.mentor import mentor_agent
from agents.group_moderator import group_moderator_agent

supabase = create_client(settings.SUPABASE_URL, settings.SUPABASE_SERVICE_ROLE_KEY)
router = APIRouter(prefix="/api/v1/chat", tags=["🤖 AI Chat & Streaming"])

class ChatMessageRequest(BaseModel):
    message: str
    limit_n: int = 10 

class GroupMessageRequest(BaseModel):
    conversation_id: str
    message: str
    limit_n: int = 15

@router.post("/mentor/chat")
async def chat_with_mentor(data: ChatMessageRequest, current_student: StudentUser = Depends(get_current_student)):
    """Обычный (не-стримящий) эндпоинт для связи с Персональным Ментором."""
    try:
        conversation_id = None
        
        # 1. Проверяем последнее сообщение
        last_msg = supabase.table("messages") \
            .select("conversation_id") \
            .eq("sender_id", current_student.id) \
            .limit(1).execute()
            
        if last_msg and getattr(last_msg, "data", None):
            conversation_id = last_msg.data[0]["conversation_id"]
        else:
            # 2. Создаем беседу, если сообщений не было
            new_conv = supabase.table("conversations").insert({"type": "personal"}).execute()
            if not new_conv or not getattr(new_conv, "data", None):
                raise HTTPException(status_code=400, detail="Supabase вернул None при создании conversations. Проверь RLS.")
            conversation_id = new_conv.data[0]["id"]

        # 3. Вставляем сообщение пользователя
        supabase.table("messages").insert({
            "conversation_id": conversation_id,
            "sender_id": current_student.id,
            "text": data.message,
            "is_ai": False
        }).execute()

        # 4. Получаем историю
        db_messages = supabase.table("messages") \
            .select("is_ai, text, created_at") \
            .eq("conversation_id", conversation_id) \
            .order("created_at", desc=True) \
            .limit(data.limit_n) \
            .execute()

        if not db_messages or not getattr(db_messages, "data", None):
            raise HTTPException(status_code=400, detail="Не удалось получить историю сообщений (вернулся None).")

        history = []
        for msg in reversed(db_messages.data):
            if msg.get("is_ai"):
                history.append(AIMessage(content=msg["text"]))
            else:
                history.append(HumanMessage(content=msg["text"]))

        # 5. Запуск LangGraph
        initial_state = {
            "messages": history,
            "student_id": current_student.id
        }
        
        final_state = mentor_agent.invoke(initial_state, config={"recursion_limit": 10})
        
        if not final_state or "messages" not in final_state or not final_state["messages"]:
            raise HTTPException(status_code=500, detail="Агент LangGraph вернул пустой стейт или не вернул сообщения.")

        ai_message_object = final_state["messages"][-1]
        ai_content = getattr(ai_message_object, "content", str(ai_message_object))

        # 6. Сохраняем ответ ИИ
        supabase.table("messages").insert({
            "conversation_id": conversation_id,
            "sender_id": None, 
            "text": ai_content,
            "is_ai": True
        }).execute()

        return {
            "status": "success",
            "mentor_answer": ai_content
        }

    except HTTPException as he:
        raise he
    except Exception as e:
        # Импортируем traceback внутри, чтобы увидеть реальную ошибку в терминале Uvicorn
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Внутренняя ошибка: {str(e)}")

@router.post("/group/chat")
async def chat_in_group(data: GroupMessageRequest, current_student: StudentUser = Depends(get_current_student)):
    """Синхронный эндпоинт групповой модерации (Наблюдатель решает, отвечать ли)."""
    try:
        # 1. Записываем сообщение пользователя в базу
        supabase.table("messages").insert({
            "conversation_id": data.conversation_id,
            "sender_id": current_student.id,
            "text": data.message,
            "is_ai": False
        }).execute()

        # 2. Безопасно получаем историю сообщений
        db_response = supabase.table("messages") \
            .select("is_ai, text, created_at") \
            .eq("conversation_id", data.conversation_id) \
            .order("created_at", desc=True) \
            .limit(data.limit_n) \
            .execute()

        if not db_response or not hasattr(db_response, "data") or db_response.data is None:
            raise HTTPException(status_code=400, detail="Не удалось получить историю сообщений из Supabase.")

        history = []
        for msg in reversed(db_response.data):
            if msg.get("is_ai"):
                history.append(AIMessage(content=msg["text"]))
            else:
                history.append(HumanMessage(content=msg["text"]))

        initial_state = {
            "messages": history,
            "conversation_id": data.conversation_id,
            "latest_user_id": current_student.id
        }

        # 3. Запускаем граф модератора
        final_state = group_moderator_agent.invoke(initial_state, config={"recursion_limit": 10})

        # 4. Проверяем, добавил ли модератор свой ответ в историю сообщений графа
        # Если количество сообщений увеличилось, значит ИИ вмешался
        if len(final_state["messages"]) > len(history):
            last_state_msg = final_state["messages"][-1]
            ai_content = last_state_msg.content
            
            # Сохраняем ответ ИИ в базу
            supabase.table("messages").insert({
                "conversation_id": data.conversation_id,
                "sender_id": None,
                "text": ai_content,
                "is_ai": True
            }).execute()

            return {
                "status": "intervened",
                "ai_response": ai_content
            }
        
        # Если длина истории не изменилась — ИИ промолчал
        return {
            "status": "ignored",
            "message": "ИИ принял решение не вмешиваться в текущее обсуждение."
        }

    except HTTPException as he:
        raise he
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Ошибка группового чата: {str(e)}")

@router.post("/stream")
async def stream_mentor_chat(data: ChatMessageRequest, current_student: StudentUser = Depends(get_current_student)):
    """
    Эндпоинт для real-time стриминга ответов Персонального Ментора через Server-Sent Events (SSE).
    Каждый токен отправляется клиенту мгновенно по мере генерации модели.
    """
    try:
        conversation_id = None
        
        # 1. Безопасная проверка последней беседы
        last_msg = supabase.table("messages") \
            .select("conversation_id") \
            .eq("sender_id", current_student.id) \
            .limit(1).execute()
            
        if last_msg and getattr(last_msg, "data", None) and len(last_msg.data) > 0:
            conversation_id = last_msg.data[0]["conversation_id"]
        else:
            # 2. Создаем беседу, если сообщений не было
            new_conv = supabase.table("conversations").insert({"type": "personal"}).execute()
            if not new_conv or not getattr(new_conv, "data", None) or len(new_conv.data) == 0:
                raise HTTPException(status_code=400, detail="Не удалось создать персональную беседу.")
            conversation_id = new_conv.data[0]["id"]

        # 3. Сохраняем сообщение пользователя
        supabase.table("messages").insert({
            "conversation_id": conversation_id,
            "sender_id": current_student.id,
            "text": data.message,
            "is_ai": False
        }).execute()

        # 4. Получаем историю
        db_messages = supabase.table("messages") \
            .select("is_ai, text, created_at") \
            .eq("conversation_id", conversation_id) \
            .order("created_at", desc=True) \
            .limit(data.limit_n) \
            .execute()

        if not db_messages or not getattr(db_messages, "data", None):
            raise HTTPException(status_code=400, detail="Не удалось загрузить историю сообщений.")

        history = []
        for msg in reversed(db_messages.data):
            if msg.get("is_ai"):
                history.append(AIMessage(content=msg["text"]))
            else:
                history.append(HumanMessage(content=msg["text"]))

        initial_state = {"messages": history, "student_id": current_student.id}

        # 5. Асинхронный генератор событий для SSE
        async def event_generator():
            full_response_text = ""
            try:
                async for event in mentor_agent.astream_events(initial_state, version="v2"):
                    kind = event.get("event")
                    
                    # Ловим чанки стриминга от LLM
                    if kind == "on_chat_model_stream":
                        chunk = event["data"].get("chunk")
                        if chunk and chunk.content:
                            token = chunk.content
                            full_response_text += token
                            yield {"event": "token", "data": json.dumps({"token": token})}
            
            except Exception as stream_err:
                print(f"--- [STREAM ERROR] Ошибка генерации потока: {str(stream_err)} ---")
                yield {"event": "error", "data": json.dumps({"error": "Внутренняя ошибка при стриминге"})}
            
            finally:
                # 6. Сохраняем итоговый текст ИИ в базу данных после завершения генерации
                if full_response_text:
                    supabase.table("messages").insert({
                        "conversation_id": conversation_id,
                        "sender_id": None, 
                        "text": full_response_text,
                        "is_ai": True
                    }).execute()
                    
                yield {"event": "done", "data": "[DONE]"}

        return EventSourceResponse(event_generator())

    except HTTPException as he:
        raise he
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Ошибка инициализации стриминга: {str(e)}")