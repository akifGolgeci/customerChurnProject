"""
dtos paketini Python modülü olarak tanımlar ve tüm DTO sınıflarını dışa aktarır.
"""

from src.dtos.customer_dto import (
    CustomerCreateRequestDTO,
    CustomerCreateResponseDTO,
    CustomerDeleteResponseDTO,
    CustomerListItemDTO,
    CustomerResponseDTO,
    CustomerUpdateRequestDTO,
    CustomerUpdateResponseDTO,
    PaginatedCustomersResponseDTO,
)
from src.dtos.prediction_dto import (
    PaginatedRiskyCustomersResponseDTO,
    PredictionHistoryItemDTO,
    PredictionHistoryResponseDTO,
    PredictionSummaryDTO,
    PredictSimulationRequestDTO,
    PredictSimulationResponseDTO,
    RiskFactorDTO,
    RiskyCustomerItemDTO,
)

__all__ = [
    "CustomerCreateRequestDTO",
    "CustomerCreateResponseDTO",
    "CustomerDeleteResponseDTO",
    "CustomerListItemDTO",
    "CustomerResponseDTO",
    "CustomerUpdateRequestDTO",
    "CustomerUpdateResponseDTO",
    "PaginatedCustomersResponseDTO",
    "PaginatedRiskyCustomersResponseDTO",
    "PredictionHistoryItemDTO",
    "PredictionHistoryResponseDTO",
    "PredictionSummaryDTO",
    "PredictSimulationRequestDTO",
    "PredictSimulationResponseDTO",
    "RiskFactorDTO",
    "RiskyCustomerItemDTO",
]
