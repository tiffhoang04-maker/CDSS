"""Store interface. One backend (SQLite) is implemented; the interface keeps the
domain layer independent of persistence."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Optional

from .models import (DerivedState, Encounter, EncounterMode, Event, EventInput, OperatorProfile, Patient,
                     PatientFieldChange, ReviewQueueItem)


class StoreError(RuntimeError):
    pass


class NotFound(StoreError):
    pass


class IsolationViolation(StoreError):
    """patient_id does not own encounter_id, or cross-encounter access attempted."""


class InvalidEvent(StoreError):
    pass


class IllegalTransition(InvalidEvent):
    pass


class EncounterClosed(InvalidEvent):
    pass


class Store(ABC):
    # patients
    @abstractmethod
    def create_patient(self, fields: dict[str, Any], schema_version: str) -> Patient: ...
    @abstractmethod
    def get_patient(self, patient_id: str) -> Patient: ...
    @abstractmethod
    def find_patients(self, name_query: str) -> list[Patient]: ...
    @abstractmethod
    def update_patient(self, patient_id: str, fields: dict[str, Any], reason: str) -> PatientFieldChange: ...
    @abstractmethod
    def patient_history(self, patient_id: str) -> list[PatientFieldChange]: ...
    # encounters
    @abstractmethod
    def open_encounter(self, patient_id: str, operator_profile: OperatorProfile, mode: EncounterMode,
                       chief_complaint: Optional[str], code_version: Optional[str],
                       kg_fingerprint: Optional[str]) -> Encounter: ...
    @abstractmethod
    def get_encounter(self, patient_id: str, encounter_id: str) -> Encounter: ...
    @abstractmethod
    def list_encounters(self, patient_id: str) -> list[Encounter]: ...
    # events
    @abstractmethod
    def append_event(self, patient_id: str, encounter_id: str, event: EventInput,
                     code_version: Optional[str] = None) -> Event: ...
    @abstractmethod
    def list_events(self, patient_id: str, encounter_id: str, since_seq: int = 0) -> list[Event]: ...
    @abstractmethod
    def get_state(self, patient_id: str, encounter_id: str) -> DerivedState: ...
    @abstractmethod
    def rebuild_state(self, patient_id: str, encounter_id: str) -> DerivedState: ...
    @abstractmethod
    def export_bundle(self, patient_id: str, encounter_id: str) -> dict[str, Any]: ...
    # curation queue (server-owned; never Neo4j)
    @abstractmethod
    def add_review_item(self, item: ReviewQueueItem) -> ReviewQueueItem: ...
    @abstractmethod
    def list_review_items(self, status: Optional[str] = None) -> list[ReviewQueueItem]: ...
