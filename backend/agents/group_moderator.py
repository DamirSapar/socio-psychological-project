from typing import TypedDict, Annotated, Literal
from pydantic import BaseModel, Field
from langchain_core.messages import SystemMessage, AIMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from auth import settings  # Предполагается, что настройки импортируются отсюда

# ==========================================
# 1. СХЕМЫ СОСТОЯНИЯ И ВЫВОДА (SCHEMAS)
# ==========================================

class GroupChatState(TypedDict):
    """Базовое состояние для группового чата."""
    messages: Annotated[list, add_messages]
    conversation_id: str
    latest_user_id: str


class ExtendedGroupChatState(GroupChatState):
    """Расширенное состояние графа, включающее решение ИИ о вмешательстве."""
    decision: bool


class ModerationDecision(BaseModel):
    """Схема структурированного ответа ИИ-Наблюдателя."""
    should_intervene: bool = Field(
        description="True, если ИИ должен вмешаться и ответить. False, если ИИ должен промолчать."
    )
    reason: str = Field(
        description="Краткое объяснение, почему принято такое решение (например: 'Студент тегнул ИИ', 'Студенты зашли в тупик')."
    )

# ==========================================
# 2. ИНИЦИАЛИЗАЦИЯ МОДЕЛЕЙ И ПРОМПТЫ
# ==========================================

# Для наблюдателя ставим temperature=0.0 для строгой и предсказуемой логики решений
observer_model = ChatOpenAI(
    model="gpt-4o-mini", 
    api_key=settings.OPENAI_API_KEY, 
    temperature=0.0
)

# Для модератора ставим temperature=0.5 для более живых, поддерживающих ответов
moderator_model = ChatOpenAI(
    model="gpt-4o-mini", 
    api_key=settings.OPENAI_API_KEY, 
    temperature=0.5
)

OBSERVER_PROMPT = (
    "Ты — невидимый ИИ-Наблюдатель в групповом учебном чате студентов.\n"
    "Твоя задача — проанализировать последнее сообщение и историю переписки и решить, нужно ли ИИ вмешаться.\n\n"
    "Критерии для вмешательства (should_intervene = True):\n"
    "1. Прямое обращение: Студент тегнул тебя, упомянул 'ИИ', 'Бот', 'Наставник' или задал прямой вопрос модератору.\n"
    "2. Тупик в обсуждении: Студенты долго спорят, запутались в терминах, выдают откровенно неверную информацию или несколько сообщений подряд не могут решить учебную задачу.\n"
    "3. Конфликт или флуд: Нарушаются правила здорового обсуждения.\n\n"
    "Критерии для молчания (should_intervene = False):\n"
    "1. Студенты активно и конструктивно общаются между собой.\n"
    "2. Последнее сообщение — это просто приветствие, смайлик или короткая реплика, не требующая экспертного ответа."
)

MODERATOR_PROMPT = (
    "Ты — Групповой ИИ-Модератор и наставник в учебном чате.\n"
    "Ты решил вмешаться, потому что это необходимо. Твоя речь должна быть дипломатичной, "
    "направляющей и поддерживающей. Не давай готовых ответов сразу — подталкивай студентов к правильному решению, "
    "задавай наводящие вопросы, сглаживай углы в спорах."
)

# ==========================================
# 3. УЗЛЫ ГРАФА (NODES)
# ==========================================

def observe_chat(state: ExtendedGroupChatState):
    """Узел-наблюдатель. Анализирует чат и выносит структурированный вердикт."""
    messages = state["messages"]
    
    # Привязываем Pydantic-схему к модели OpenAI
    structured_observer = observer_model.with_structured_output(ModerationDecision)
    
    # Собираем контекст: системный промпт + история сообщений
    full_messages = [SystemMessage(content=OBSERVER_PROMPT)] + messages
    
    # Вызываем модель
    decision: ModerationDecision = structured_observer.invoke(full_messages)
    
    print(f"\n[Наблюдатель]: Вмешаться? -> {decision.should_intervene}. Причина: {decision.reason}")
    
    # Записываем решение в состояние графа
    return {"decision": decision.should_intervene}


def call_moderator(state: ExtendedGroupChatState):
    """Узел-модератор. Генерирует текстовый ответ для группы студентов."""
    messages = state["messages"]
    
    full_messages = [SystemMessage(content=MODERATOR_PROMPT)] + messages
    response = moderator_model.invoke(full_messages)
    
    # Возвращаем ответ в список сообщений (add_messages автоматически добавит его в конец)
    return {"messages": [response]}

# ==========================================
# 4. СВЯЗИ И СБОРКА ГРАФА (EDGES & COMPILATION)
# ==========================================

def route_decision(state: ExtendedGroupChatState) -> Literal["moderator", "__end__"]:
    """Условная логика (Router). Решает, куда направить граф на основе вердикта наблюдателя."""
    if state.get("decision") is True:
        return "moderator"
    return END


# Инициализируем граф
workflow = StateGraph(ExtendedGroupChatState)

# Добавляем узлы
workflow.add_node("observer", observe_chat)
workflow.add_node("moderator", call_moderator)

# Устанавливаем точку входа
workflow.set_entry_point("observer")

# Настраиваем условный переход после узла анализа
workflow.add_conditional_edges(
    "observer",
    route_decision,
    {
        "moderator": "moderator",
        END: END
    }
)

# После ответа модератора завершаем работу графа
workflow.add_edge("moderator", END)

# Компилируем агента для экспорта
group_moderator_agent = workflow.compile()

# ==========================================
# 5. ТЕСТОВЫЙ ЗАПУСК (БЕЗ FASTAPI)
# ==========================================
if __name__ == "__main__":
    from langchain_core.messages import HumanMessage
    
    # Тест ситуации 1: Студенты справляются сами (Должен промолчать)
    test_state_silent = {
        "messages": [
            HumanMessage(content="Привет! Кто знает, как установить pgvector?"),
            HumanMessage(content="О, там просто: через `create extension if not exists vector;` прямо в консоли Postgres!"),
            HumanMessage(content="Супер, спасибо, сейчас проверю.")
        ],
        "conversation_id": "test-group-123",
        "latest_user_id": "user-abc"
    }

    # Тест ситуации 2: Прямой тег или тупик (Должен ответить)
    test_state_intervene = {
        "messages": [
            HumanMessage(content="Мы уже час бьемся над этой ошибкой синтаксиса в RPC."),
            HumanMessage(content="Да, ничего не выходит, база пишет wrong number of parameters."),
            HumanMessage(content="ИИ Наставник, подскажи, в чем может быть дело, если мы передаем 3 параметра вместо 4?")
        ],
        "conversation_id": "test-group-123",
        "latest_user_id": "user-xyz"
    }

    print("--- ТЕСТ 1: Спокойное обсуждение ---")
    result_1 = group_moderator_agent.invoke(test_state_silent)
    last_msg_1 = result_1["messages"][-1]
    print(f"Итог: Последнее сообщение от ИИ? -> {isinstance(last_msg_1, AIMessage)}")

    print("\n--- ТЕСТ 2: Запрос помощи / Тупик ---")
    result_2 = group_moderator_agent.invoke(test_state_intervene)
    last_msg_2 = result_2["messages"][-1]
    if isinstance(last_msg_2, AIMessage):
        print(f"Ответ ИИ: {last_msg_2.content}")