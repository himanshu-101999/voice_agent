from sqlalchemy import Boolean, Column, ForeignKey, Integer, String, DateTime, Text,BigInteger
from datetime import datetime
from sqlalchemy.orm import relationship
from app.database.connection import Base

class Admin(Base):
    __tablename__ = "admins"

    id = Column(Integer, primary_key=True, index=True)

    name = Column(String(100), nullable=False)
    email = Column(String(150), unique=True, nullable=False)
    phone_no = Column(BigInteger, nullable=True)

    organization_id = Column(Integer,ForeignKey("organizations.id", ondelete="CASCADE"),nullable=False)
    org_name = Column(String(150), nullable=False)

    hashed_password = Column(String, nullable=True)

    description = Column(Text, nullable=True)
    queries_solved_count = Column(Integer, default=0)
    is_verified = Column(Boolean, default=False)
    role_type = Column(String(50), default="admin") 

    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    role = Column(Integer, default=3)

    organization = relationship("Organization", back_populates="admins")
