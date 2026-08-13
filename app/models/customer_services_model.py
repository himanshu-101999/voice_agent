from sqlalchemy import Column, Integer, String, DateTime, Boolean, ForeignKey,Text, Date, Float
from sqlalchemy.orm import relationship
from sqlalchemy.dialects.postgresql import JSONB
from datetime import datetime
from app.database.connection import Base


class ServiceNameLookup(Base):
    __tablename__ = "service_name_lookup"

    id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey("organizations.id",ondelete="CASCADE"), nullable=False)

    service_name = Column(String(100), nullable=False)
    description = Column(Text)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    customers = relationship(
        "CustomerService",
        back_populates="service",
        cascade="all, delete-orphan",
        passive_deletes=True
    )



class CustomerService(Base):
    __tablename__ = "customer_services"

    id = Column(Integer, primary_key=True)
    customer_id = Column(Integer,ForeignKey("customers.id", ondelete="CASCADE"),nullable=False)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    customer_service_id = Column(Integer, ForeignKey("service_name_lookup.id"), nullable=False)

    service_start_date = Column(Date)
    service_end_date = Column(Date)
    service_status = Column(String(50))
    price = Column(Float)
    billing_cycle = Column(String(50))
    renewal_date = Column(Date)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    service = relationship(
        "ServiceNameLookup",
        back_populates="customers",
        passive_deletes=True
    )
    customer = relationship("Customer", back_populates="services_rel")


