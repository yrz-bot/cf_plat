class PlatOpticsError(Exception):
    """Base application error."""


class ConfigError(PlatOpticsError):
    """Raised when JSON configuration is invalid."""


class SerialServerError(PlatOpticsError):
    """Raised for TCP serial server communication failures."""


class CommandError(PlatOpticsError):
    """Raised when command encoding or validation fails."""


class OpticalAxisError(PlatOpticsError):
    """Raised when image analysis cannot produce a valid result."""

