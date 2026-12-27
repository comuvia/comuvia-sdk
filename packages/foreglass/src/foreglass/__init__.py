"""ForeGlass: optional reader for public ForeGlass artifacts, built on comuvia.

Reads the published artifacts explicitly and within bounds, retains their exact bytes,
keeps an accepted snapshot that incomplete intake can never replace, and normalizes only
the semantics those artifacts declare into comuvia records. The submodule ``foreglass.verify``
(``python -m foreglass.verify <folder>``) checks a published sealed forecast record set
offline: sidecars, the ledger chain, the frozen copy, OpenTimestamps proofs (parsed, never
verified against Bitcoin), named outputs and order. It is imported on demand, not here.
Importing or constructing anything makes no network request.
"""

__version__ = "0.3.0"

from .capabilities import capabilities
from .catalog import FIELD_MEANINGS, Lane, LaneCatalog, Reading, ReadingFreshness, check_reading_freshness, read_reading
from .client import ARTIFACTS, Artifact, HttpsTransport, PublicClient
from .intake import Finding, IntakeResult, Snapshot, SnapshotArchive, replay_bundle
from .normalize import NormalizationError, NormalizationResult, NotMapped, encode_identifier, normalize
from .open_data import (
    FED_SLOOS_DATASET_ID,
    FED_SLOOS_SCHEMA,
    KNOWN_FED_SLOOS_TOP_LEVEL_FIELDS,
    OPEN_DATA_CATALOG_SCHEMA,
    SENTINEL_VALUE,
    FedSloosOriginator,
    FedSloosPanel,
    FedSloosRow,
    FedSloosTidyRow,
    FedSloosVerification,
    OpenDataDigestCheck,
    find_catalog_dataset,
    read_fed_sloos,
    verify_fed_sloos,
    verify_open_data_bytes,
)
from .radar import (
    KNOWN_RADAR_TOP_LEVEL_FIELDS,
    RADAR_SCHEMA_VERSION,
    RadarIssuer,
    RadarState,
    RadarTreasuryPoint,
    RadarVerification,
    read_radar_state,
    verify_radar_state,
)

__all__ = [
    "ARTIFACTS",
    "Artifact",
    "FED_SLOOS_DATASET_ID",
    "FED_SLOOS_SCHEMA",
    "FIELD_MEANINGS",
    "FedSloosOriginator",
    "FedSloosPanel",
    "FedSloosRow",
    "FedSloosTidyRow",
    "FedSloosVerification",
    "Finding",
    "HttpsTransport",
    "IntakeResult",
    "KNOWN_FED_SLOOS_TOP_LEVEL_FIELDS",
    "KNOWN_RADAR_TOP_LEVEL_FIELDS",
    "Lane",
    "LaneCatalog",
    "NormalizationError",
    "NormalizationResult",
    "NotMapped",
    "OPEN_DATA_CATALOG_SCHEMA",
    "OpenDataDigestCheck",
    "PublicClient",
    "RADAR_SCHEMA_VERSION",
    "RadarIssuer",
    "RadarState",
    "RadarTreasuryPoint",
    "RadarVerification",
    "Reading",
    "ReadingFreshness",
    "SENTINEL_VALUE",
    "Snapshot",
    "SnapshotArchive",
    "capabilities",
    "check_reading_freshness",
    "encode_identifier",
    "find_catalog_dataset",
    "normalize",
    "read_fed_sloos",
    "read_radar_state",
    "read_reading",
    "replay_bundle",
    "verify_fed_sloos",
    "verify_open_data_bytes",
    "verify_radar_state",
]
