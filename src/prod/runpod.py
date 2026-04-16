from dataclasses import dataclass, asdict
from typing import Dict, Any

import requests


# See https://docs.runpod.io/api-reference
class RunpodAPI:
    def __init__(self, token: str):
        self.base_url = "https://rest.runpod.io/v1"
        self.token = token
        self.headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json"
        }

    def create_pod(self, allowed_cuda_versions: list[str], docker_start_cmd: list[str], gpu_count: int,
                   gpu_type_ids: list[str], name: str, network_volume_id: str, template_id: str, workspace_path: str) -> \
    Dict[str, Any]:
        url = f"{self.base_url}/pods"

        payload = {
            "allowedCudaVersions": allowed_cuda_versions,
            "dockerStartCmd": docker_start_cmd,
            "gpuCount": gpu_count,
            "gpuTypeIds": gpu_type_ids,
            "name": name,
            "networkVolumeId": network_volume_id,
            "templateId": template_id,
            "volumeMountPath": workspace_path
        }

        response = requests.post(url, json=payload, headers=self.headers)
        response.raise_for_status()
        return response.json()

    def get_pod(self, pod_id: str) -> Dict[str, Any]:
        url = f"{self.base_url}/pods/{pod_id}"
        response = requests.get(url, headers=self.headers)
        response.raise_for_status()
        return response.json()

    def stop_pod(self, pod_id: str) -> Dict[str, Any]:
        url = f"{self.base_url}/pods/{pod_id}/stop"
        response = requests.post(url, headers=self.headers)
        response.raise_for_status()
        return response.json()

    def delete_pod(self, pod_id: str) -> Dict[str, Any]:
        url = f"{self.base_url}/pods/{pod_id}"
        response = requests.delete(url, headers=self.headers)
        response.raise_for_status()
        return response.json()


@dataclass
class ExitMessage:
    code: int
    content: str

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict):
        return cls(**data)
