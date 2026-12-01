"""Base adapter interface for V2 VentilatorIntelligence.

Defines the contract for data adapters that feed readings into the
V2 StreamAnalyzer pipeline. Each adapter is responsible for:

1. Reading data from its source (serial port, HTTP endpoint, etc.)
2. Transforming raw values into the V2 parameter schema
3. Handling connection state and reconnection
4. Providing calibration metadata
5. Generating structured events when qualifying conditions are met
"""

from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from typing import Any, Dict, Optional, Tuple


class BaseAdapter(ABC):
    """Abstract base class for all V2 data adapters."""

    def __init__(self, backend_url: str, source_name: str):
        self.backend_url = backend_url.rstrip("/")
        self.source_name = source_name  # "hardware" or "openvent"
        self.running = False
        self.last_ts: Optional[float] = None  # Last valid timestamp for ordering
        self.connected = False
        self.reading_count = 0
        self.error_count = 0
        self.consecutive_missing = 0
        self.max_consecutive_missing = 5

    @abstractmethod
    def start(self) -> None:
        """Start the adapter's main loop."""
        pass

    @abstractmethod
    def stop(self) -> None:
        """Stop the adapter's main loop."""
        pass

    @abstractmethod
    def get_status(self) -> dict:
        """Return adapter status for dashboard display."""
        pass

    @abstractmethod
    def get_calibration(self) -> dict:
        """Return calibration state for this adapter."""
        pass

    def validate_and_transform(self, raw: dict) -> Optional[dict]:
        """Validate and transform raw data into a V2 reading dict.
        
        Subclasses should override this or call super().validate_and_transform()
        and then add source-specific transformations.
        """
        return raw

    def is_valid_reading(self, reading: dict) -> bool:
        """Check if a transformed reading has valid essential fields."""
        return reading is not None and bool(reading.get("timestamp")) and reading.get("mode")

    def handle_missing_data(self, last_ts: Optional[float]) -> Tuple[Optional[float], bool]:
        """Handle consecutive missing data detection.
        
        Returns (last_ts, should_flag_disconnect)
        """
        if self.last_ts is None:
            return last_ts, False
        
        age = time.time() - self.last_ts
        if age > 5.0:  # More than 5 seconds since last reading
            self.consecutive_missing += 1
            if self.consecutive_missing >= self.max_consecutive_missing:
                return last_ts, True  # Flag disconnect
        else:
            self.consecutive_missing = 0
        
        return last_ts, False