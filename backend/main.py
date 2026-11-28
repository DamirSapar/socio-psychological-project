from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from routers.auth import router as auth_router
from routers.users import router as users_router
from routers.matching import router as matching_router
from routers.chat import router as chat_router

app = FastAPI(
    title="AI Educational Platform API",
    description="Чистая архитектура с раздельными роутерами.",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Подключаем роутеры
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(matching_router)
app.include_router(chat_router)