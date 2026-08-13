from sqlalchemy import Column, Integer, String, ForeignKey,DateTime
from sqlalchemy.orm import relationship
from app.database.connection import Base
from sqlalchemy.dialects.postgresql import JSONB
from datetime import datetime

class Category(Base):
    __tablename__ = "categories"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)

    issue_routing_channel = Column(String, nullable=True)
    suggested_sla = Column(String, nullable=True)
    priority = Column(String, nullable=True)

    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    organization = relationship("Organization", back_populates="categories")

    issues = relationship("Issue", back_populates="category", cascade="all, delete-orphan")


class Issue(Base):
    __tablename__ = "issues"

    id = Column(Integer, primary_key=True)
    issue = Column(String, nullable=False)
    category_id = Column(Integer, ForeignKey("categories.id", ondelete="CASCADE"), nullable=False)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)

    category = relationship("Category", back_populates="issues")
    organization = relationship("Organization", back_populates="issues")
    steps = relationship("Step", back_populates="issue", cascade="all, delete-orphan")


class Step(Base):
    __tablename__ = "steps"

    id = Column(Integer, primary_key=True)
    step_number = Column(Integer, nullable=False)
    description = Column(String, nullable=False)
    issue_id = Column(Integer, ForeignKey("issues.id", ondelete="CASCADE"), nullable=False)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)

    issue = relationship("Issue", back_populates="steps")
    organization = relationship("Organization", back_populates="steps")
    


class GeneralData(Base):
    __tablename__ = "general_data"

    id = Column(Integer, primary_key=True)

    organization_id = Column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False
    )
    admin_id = Column(Integer, nullable=True)

    dataset_name = Column(String(200), nullable=False)

    data_type = Column(String(50), nullable=True)
#     bot_id = Column(
#     Integer,
#     ForeignKey("bots.id", ondelete="CASCADE"),
#     nullable=False
# )


    columns_schema = Column(JSONB, nullable=False)

    rows_data = Column(JSONB, nullable=False)

    created_at = Column(DateTime, default=datetime.utcnow)

    organization = relationship("Organization")


class DatasetTypeOption(Base):
    __tablename__ = "dataset_type_options"

    id = Column(Integer, primary_key=True)
    organization_id = Column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False
    )
    data_type = Column(String(50), nullable=False) 
    # bot_id = Column(Integer,ForeignKey("bots.id", ondelete="CASCADE"),nullable=True)
    dataset_type = Column(String(100), nullable=False)
    admin_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    organization = relationship(
        "Organization",
        back_populates="dataset_type_options",
        passive_deletes=True
    )

