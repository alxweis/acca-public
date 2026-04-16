from dataclasses import dataclass


@dataclass
class ModelConfig:
    text_model: str | None
    vision_model: str | None


def load_model_config(d: dict) -> ModelConfig:
    return ModelConfig(**d)
