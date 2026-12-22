"""Identity of a memory vector across concurrent embedding and storage, including a return to a previous model."""

from collections.abc import Sequence

from dotagent.core.types import FrozenModel

MODEL_KEY = "memory.embed_model"


class EmbeddingEpoch(FrozenModel):
    model: str | None
    width: int | None
    generation: int


class MemoryEmbedding(FrozenModel):
    epoch: EmbeddingEpoch
    values: tuple[float, ...]


# A store without a configured model can hold fixture vectors. A managed store accepts only a stamped result.
type StoreVector = Sequence[float] | MemoryEmbedding
