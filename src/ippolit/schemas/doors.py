"""Schemas for the door sensors (Zigbee2MQTT)."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class DoorSensorRead(BaseModel):
    """A contact sensor and what it last reported (times in UTC)."""

    id: int
    name: str = Field(..., description="Friendly name in Zigbee2MQTT")
    model: Optional[str] = None
    is_open: Optional[bool] = Field(None, description="None until it first reported")
    since: Optional[datetime] = Field(None, description="When it last opened or closed")
    battery: Optional[int] = Field(None, description="Percent")
    voltage: Optional[int] = Field(None, description="mV")
    linkquality: Optional[int] = Field(None, description="0-255")
    tamper: Optional[bool] = None
    last_seen_at: Optional[datetime] = None


class DoorStatus(BaseModel):
    configured: bool
    connected: bool = Field(..., description="ippolit is connected to the MQTT broker")
    bridge: Optional[str] = Field(None, description="Zigbee2MQTT: online or offline")
    permit_join: bool = False
    permit_join_end: Optional[datetime] = None
    sensors: List[DoorSensorRead] = []


class DoorEventRead(BaseModel):
    """The door was opened or closed (time in UTC)."""

    id: int
    door: str
    sensor_id: int
    at: datetime
    is_open: bool
    late: bool = Field(False, description="Only learned after a restart: the time is when the sensor "
                                          "last spoke, and changes in between were not seen")
    open_seconds: Optional[float] = Field(None, description="For an opening: how long until it was "
                                                            "closed again; None while open or unknown")
    not_leaving: bool = Field(False, description="Marked by the user: nobody left or came in at this "
                                                 "opening, so presence signals do not flip")


class DoorEvents(BaseModel):
    events: List[DoorEventRead]


class DoorEventMark(BaseModel):
    not_leaving: bool = Field(..., description="True: this opening does not flip presence signals")


class PresenceChangeRead(BaseModel):
    """A change of a presence signal (time in UTC)."""

    at: datetime
    indoors: bool
    cause: str = Field(..., description="set: set by hand; door: an opening of the door")
    event_id: Optional[int] = Field(None, description="The opening, for cause door")


class PresenceRead(BaseModel):
    id: int
    name: str
    door: str
    sensor_id: int
    indoors: Optional[bool] = Field(None, description="Now; None before it was first set")
    since: Optional[datetime] = None
    cause: Optional[str] = Field(None, description="Of the last change: set or door")
    indoors_at_start: Optional[bool] = Field(None, description="With start: the state at that moment")
    changes: List[PresenceChangeRead] = Field([], description="With start/end: the changes in that range, "
                                                              "oldest first")


class PresenceList(BaseModel):
    signals: List[PresenceRead]


class PresenceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    door: str = Field(..., description="Name of the door sensor")
    indoors: bool = True
    at: Optional[datetime] = Field(None, description="Default now")


class PresenceSet(BaseModel):
    indoors: bool
    at: Optional[datetime] = Field(None, description="Default now")
