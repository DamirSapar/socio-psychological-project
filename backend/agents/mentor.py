from typing import TypedDict, Annotated
from langchain_core.messages import SystemMessage
from langchain_openai import ChatOpenAI
from langchain_core.tools import tool
from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, InjectedState

# 1. Из auth импортируем ТОЛЬКО настройки настроек settings
from auth import settings
# 2. Создаем СВОЙ локальный клиент Supabase для агента, используя Service Role Key
from supabase import create_client, Client
supabase: Client = create_client(settings.SUPABASE_URL, settings.SUPABASE_SERVICE_ROLE_KEY)

# ==========================================
# 1. СОСТОЯНИЕ ГРАФА (STATE)
# ==========================================
class ChatState(TypedDict):
    messages: Annotated[list, add_messages]
    student_id: str


# ==========================================
# 2. ОПРЕДЕЛЕНИЕ ИНСТРУМЕНТОВ (TOOLS)
# ==========================================
# Используем InjectedState, чтобы автоматически прокидывать student_id из графа.
# Модель OpenAI НЕ видит этот параметр и не пытается его заполнить сама.

@tool
def get_student_profile_info(state: Annotated[dict, InjectedState]) -> dict:
    """Утилита для получения актуальной информации о профиле студента: его возрасте, био и интересах."""
    student_id = state.get("student_id")
    print(f"--- [DEBUG TOOL] Запрос профиля для student_id: {student_id} ---")
    
    if not student_id:
        return {"error": "Идентификатор студента не найден в сессии."}

    try:
        result = supabase.table("profiles") \
            .select("age", "bio") \
            .eq("id", student_id) \
            .maybe_single() \
            .execute()
        
        print(f"--- [DEBUG TOOL] Ответ Supabase: {result} ---")
        
        # Безопасная проверка на NoneType
        if not result or not hasattr(result, "data") or result.data is None:
            return {"error": f"Профиль для студента {student_id} не найден в таблице profiles или доступ заблокирован RLS."}
            
        return result.data
        
    except Exception as e:
        print(f"--- [DEBUG TOOL] Исключение при запросе к Supabase: {str(e)} ---")
        return {"error": f"Ошибка при обращении к базе данных: {str(e)}"}


@tool
def search_similar_students(state: Annotated[dict, InjectedState], limit: int = 3) -> list:
    """Ищет похожих студентов по интересам и эмбеддингам через векторный мэтчинг в Supabase."""
    student_id = state.get("student_id")
    if not student_id:
        return [{"error": "Идентификатор студента не найден в сессии."}]

    # Достаем эмбеддинг текущего пользователя
    current_profile = supabase.table("profiles").select("embedding").eq("id", student_id).maybe_single().execute()
    
    # БЕЗОПАСНАЯ ПРОВЕРКА
    if not current_profile or not hasattr(current_profile, "data") or not current_profile.data or not current_profile.data.get("embedding"):
        return [{"error": "У текущего пользователя нет сгенерированного эмбеддинга или профиль отсутствует."}]
    
    # Вызываем RPC-функцию match_users в Postgres
    match_response = supabase.rpc("match_users", {
        "query_embedding": current_profile.data["embedding"],
        "match_threshold": 0.3,
        "match_count": limit,
        "exclude_user_id": student_id
    }).execute()
    
    matches = match_response.data or []
    filtered = [m for m in matches if m.get("id") != student_id]
    return filtered[:limit]

# Список инструментов, доступных ментору
tools = [get_student_profile_info, search_similar_students]


# ==========================================
# 3. НАСТРОЙКА МОДЕЛИ
# ==========================================
model = ChatOpenAI(
    model="gpt-4o-mini", 
    api_key=settings.OPENAI_API_KEY, 
    temperature=0.4
).bind_tools(tools)


# ==========================================
# 4. УЗЛЫ И ЛОГИКА ГРАФА (NODES & EDGES)
# ==========================================
SYSTEM_PROMPT = (
    "Ты — персональный ИИ-Наставник. Твой стиль: эмпатичный, структурированный, поддерживающий.\n"
    "У тебя есть доступ к инструментам получения профиля и поиска похожих студентов.\n"
    "Если студент просит найти кого-то или тебе нужно больше контекста о его целях, смело вызывай инструменты.\n"
    "Тебе НЕ нужно передавать ID пользователя в инструменты, система сделает это автоматически под капотом."
)

def call_mentor(state: ChatState):
    messages = state["messages"]
    student_id = state["student_id"]
    
    # Формируем динамический контекст для системного сообщения
    mentor_context = f"{SYSTEM_PROMPT}\n\nКонтекст текущей сессии: студент авторизован с ID: {student_id}"
    
    # Подкладываем SystemMessage в начало списка сообщений ТОЛЬКО для отправки в модель.
    # Мы не сохраняем его в state["messages"], чтобы избежать бесконечного дублирования при циклах.
    full_messages = [SystemMessage(content=mentor_context)] + messages
    
    response = model.invoke(full_messages)
    return {"messages": [response]}


def should_continue(state: ChatState):
    last_message = state["messages"][-1]
    # Если модель сгенерировала tool_calls, перенаправляем в узел инструментов
    if getattr(last_message, "tool_calls", None):
        return "tools"
    return END


# ==========================================
# 5. СБОРКА И КОМПИЛЯЦИЯ ГРАФА
# ==========================================
workflow = StateGraph(ChatState)

# Добавляем узлы
workflow.add_node("mentor", call_mentor)
workflow.add_node("tools", ToolNode(tools))

# Настраиваем связи
workflow.set_entry_point("mentor")

workflow.add_conditional_edges(
    "mentor",
    should_continue,
    {
        "tools": "tools",
        END: END
    }
)

workflow.add_edge("tools", "mentor")

mentor_agent = workflow.compile()


# ==========================================
# 6. ПРИМЕР ЗАПУСКА АГЕНТА (ДЛЯ ТЕСТА)
# ==========================================
if __name__ == "__main__":
    import asyncio

    async def test_run():
        # Начальное состояние сессии
        initial_state = {
            "messages": [
                {"role": "user", "content": "Привет! Подбери мне ребят, с которыми можно пообщаться на тему учебы."}
            ],
            "student_id": "c3a646c2-b88a-493a-a106-cf4c7b64bb9b"  # Пример UUID из вашей базы
        }

        # recursion_limit=10 защищает от случайного зависания в бесконечном цикле
        config = {"recursion_limit": 10}

        print("--- Запуск Агента ---")
        async for event in mentor_agent.astream(initial_state, config=config):
            for node, output in event.items():
                print(f"\n[Узел: {node}]")
                if "messages" in output:
                    last_msg = output["messages"][-1]
                    if hasattr(last_msg, "content") and last_msg.content:
                        print(f"Ответ: {last_msg.content}")
                    if getattr(last_msg, "tool_calls", None):
                        print(f"Вызов инструментов: {last_msg.tool_calls}")

    # Запускаем асинхронный тест
    asyncio.run(test_run())