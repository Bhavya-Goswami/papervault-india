from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, Text, DateTime, Boolean, Index
from sqlalchemy.orm import declarative_base

Base = declarative_base()


def utcnow():
    return datetime.now(timezone.utc)


class Paper(Base):
    __tablename__ = "papers"
    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(512), nullable=False, index=True)
    board = Column(String(32), index=True)
    examination = Column(String(128), index=True)
    class_level = Column(Integer, index=True)
    subject = Column(String(128), index=True)
    year = Column(Integer, index=True)
    medium = Column(String(32))
    examination_type = Column(String(32), index=True)  # board|competitive|compartment
    document_type = Column(String(48), index=True)  # previous_year_question_paper|sample_paper|question_bank|answer_key|marking_scheme|unknown
    source_name = Column(String(128), index=True)
    source_domain = Column(String(256), index=True)
    source_page_url = Column(String(1024))
    pdf_url = Column(String(2048), nullable=False)  # document URL (PDF, or official ZIP bundle for CBSE QP)
    file_type = Column(String(16))  # pdf | zip
    extracted_text = Column(Text)
    is_scanned = Column(Boolean, default=False)
    page_count = Column(Integer)
    verification_status = Column(String(32), default="discovered", index=True)
    # discovered | reachable | validated | verified_official | invalid | unavailable
    first_discovered_at = Column(DateTime(timezone=True), default=utcnow)
    last_checked_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    content_hash = Column(String(64), index=True)
    normalized_url = Column(String(2048), unique=True, nullable=False, index=True)

    __table_args__ = (
        Index("ix_papers_board_class_subject_year", "board", "class_level", "subject", "year"),
    )

    def to_dict(self):
        return {
            "id": self.id, "title": self.title, "board": self.board,
            "examination": self.examination, "class_level": self.class_level,
            "subject": self.subject, "year": self.year, "medium": self.medium,
            "examination_type": self.examination_type, "document_type": self.document_type,
            "source_name": self.source_name, "source_domain": self.source_domain,
            "source_page_url": self.source_page_url, "pdf_url": self.pdf_url,
            "file_type": self.file_type, "extracted_text": (self.extracted_text or "")[:2000] or None,
            "is_scanned": bool(self.is_scanned), "page_count": self.page_count,
            "verification_status": self.verification_status,
            "first_discovered_at": self.first_discovered_at.isoformat() if self.first_discovered_at else None,
            "last_checked_at": self.last_checked_at.isoformat() if self.last_checked_at else None,
            "content_hash": self.content_hash,
        }
