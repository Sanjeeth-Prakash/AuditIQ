from sqlalchemy import (
    Column, Integer, String, Float, Boolean, Text, DateTime, ForeignKey, JSON
)
from sqlalchemy.orm import relationship
from datetime import datetime, timezone
from ..database import Base


class CallBatch(Base):
    __tablename__ = "call_batches"

    id = Column(Integer, primary_key=True, index=True)
    batch_name = Column(String, default="Batch")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    total_calls = Column(Integer, default=0)
    complete_calls = Column(Integer, default=0)

    calls = relationship("Call", back_populates="batch")


class CustomerMetadata(Base):
    __tablename__ = "customer_metadata"

    id = Column(Integer, primary_key=True, index=True)
    call_id = Column(Integer, ForeignKey("calls.id"), nullable=False, unique=True, index=True)

    customer_number = Column(String, index=True)
    customer_name = Column(String)
    loan_type = Column(String)              # personal_loan | home_loan | auto_loan | credit_card | overdraft | other
    loan_amount = Column(Float)
    outstanding_balance = Column(Float)
    days_past_due = Column(Integer)
    previous_payment_history = Column(String)   # good | irregular | poor | no_history
    agent_notes = Column(Text)                   # pre-call notes from the agent
    contact_attempt_number = Column(Integer, default=1)

    call = relationship("Call", back_populates="customer_metadata")


class Call(Base):
    __tablename__ = "calls"

    id = Column(Integer, primary_key=True, index=True)
    filename = Column(String, nullable=False)
    original_filename = Column(String)
    agent_name = Column(String, default="Unknown")
    language = Column(String, default="en")
    duration_seconds = Column(Float, default=0.0)
    status = Column(String, default="pending")  # pending | processing | complete | failed
    error_message = Column(Text)
    source = Column(String, default="audio")    # audio | transcript_paste

    # Batch link
    batch_id = Column(Integer, ForeignKey("call_batches.id"), nullable=True, index=True)

    # Scores
    overall_score = Column(Float)
    csat_prediction = Column(Float)         # 1–5

    # Talk stats
    agent_talk_ratio = Column(Float)
    customer_talk_ratio = Column(Float)
    dead_air_seconds = Column(Float, default=0.0)
    total_utterances = Column(Integer, default=0)

    # Metadata
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    processed_at = Column(DateTime)

    # Relationships
    batch = relationship("CallBatch", back_populates="calls")
    customer_metadata = relationship("CustomerMetadata", back_populates="call", uselist=False, cascade="all, delete-orphan")
    utterances = relationship("Utterance", back_populates="call", cascade="all, delete-orphan")
    qa_scores = relationship("QAScore", back_populates="call", cascade="all, delete-orphan")
    analysis = relationship("CallAnalysis", back_populates="call", uselist=False, cascade="all, delete-orphan")


class Utterance(Base):
    __tablename__ = "utterances"

    id = Column(Integer, primary_key=True, index=True)
    call_id = Column(Integer, ForeignKey("calls.id"), nullable=False, index=True)
    sequence = Column(Integer, nullable=False)

    speaker_label = Column(String)
    speaker_role = Column(String)           # agent | customer | unknown
    start_time = Column(Float, default=0.0)
    end_time = Column(Float, default=0.0)
    text = Column(Text, nullable=False)
    translated_text = Column(Text)

    sentiment = Column(String, default="neutral")   # positive | neutral | negative
    sentiment_score = Column(Float, default=0.0)    # -1.0 to 1.0
    is_flagged = Column(Boolean, default=False)
    flag_reason = Column(String)

    call = relationship("Call", back_populates="utterances")


class QAScore(Base):
    __tablename__ = "qa_scores"

    id = Column(Integer, primary_key=True, index=True)
    call_id = Column(Integer, ForeignKey("calls.id"), nullable=False, index=True)
    criterion_id = Column(String, nullable=False)
    criterion_name = Column(String)
    category = Column(String)
    score = Column(Float)           # 0–100
    weight = Column(Float)
    weighted_score = Column(Float)  # score * weight / 100
    reasoning = Column(Text)
    evidence = Column(Text)

    call = relationship("Call", back_populates="qa_scores")


class CallAnalysis(Base):
    __tablename__ = "call_analyses"

    id = Column(Integer, primary_key=True, index=True)
    call_id = Column(Integer, ForeignKey("calls.id"), nullable=False, unique=True)

    summary = Column(Text)
    key_topics = Column(JSON)               # list[str]
    complaint_topics = Column(JSON)         # list[str]
    complaint_category = Column(String)     # from analytics.complaint_categories
    flagged_moments = Column(JSON)          # list[{time, type, description}]
    agent_speaker_label = Column(String)
    raw_transcript_csv = Column(Text)

    # Banking-specific analytics
    propensity_to_pay = Column(Float)       # 1–10
    non_payment_reason = Column(String)     # from analytics.non_payment_reasons
    what_agent_missed = Column(JSON)        # list[str] — specific missed actions
    suggested_actions = Column(JSON)        # list[str] — what could have improved collection

    call = relationship("Call", back_populates="analysis")
