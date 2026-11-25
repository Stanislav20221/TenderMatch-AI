from fastapi import FastAPI

from app.api.routes import router

app = FastAPI(
    title="TenderMatch AI",
    description="Инфраструктура и каталог оборудования водоснабжения и водоотведения.",
    version="0.1.0",
)
app.include_router(router)
