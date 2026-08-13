from datetime import datetime
from sqlalchemy import Column, DateTime, Integer, String
from app.database.connection import Base
from sqlalchemy.orm import relationship

class SuperAdmin(Base):
    __tablename__ = "super_admins"

    id = Column(Integer, primary_key=True, index=True)

    name = Column(String(100), nullable=False)
    email = Column(String(150), unique=True, nullable=False)
    phone_no = Column(String(20), nullable=True)    
    location = Column(String(150), nullable=True)
    position = Column(String(100), nullable=True)

    hashed_password = Column(String, nullable=False)

    role = Column(Integer, default=1)

    created_at = Column(DateTime, default=datetime.utcnow)
    organizations = relationship("Organization",back_populates="super_admin",cascade="all, delete-orphan")