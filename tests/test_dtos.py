"""
==============================================================================
DTO DOĞRULAMA BİRİM TESTLERİ (tests/test_dtos.py)
==============================================================================
Pydantic v2 istek/yanıt şemalarının (CustomerCreate, CustomerUpdate,
PredictSimulation, LoginRequest) whitespace temizleme, finansal truncation,
ekstra/null alan reddi ve T.C. Kimlik/yaş kurallarını doğrular.

Çalıştırmak için: python -m unittest tests/test_dtos.py -v
==============================================================================
"""

import unittest

from pydantic import ValidationError

from src.dtos.auth_dto import (
    LoginRequestDTO,
    LoginResponseDTO,
    RefreshTokenRequestDTO,
    UserInfoDTO,
)
from src.dtos.customer_dto import (
    CustomerCreateRequestDTO,
    CustomerUpdateRequestDTO,
)
from src.dtos.prediction_dto import PredictSimulationRequestDTO
from src.validations.validators import MAX_BALANCE, MAX_ESTIMATED_SALARY


class TestDTOValidations(unittest.TestCase):
    """Pydantic DTO doğrulama, whitespace, null, ekstra alan ve truncation testleri."""

    def test_create_dto_valid_turkish_date_and_truncation(self):
        dto = CustomerCreateRequestDTO(
            tc_no=" 48291038472 ",
            first_name="  mehmet   ali  ",
            last_name=" yılmaz ",
            gender=" Male ",
            date_of_birth="20-05-1990",
            city=" istanbul ",
            balance=1234.569,
            estimated_salary=50000.199,
        )
        self.assertEqual(dto.tc_no, "48291038472")
        self.assertEqual(dto.first_name, "Mehmet Ali")
        self.assertEqual(dto.last_name, "Yılmaz")
        self.assertEqual(dto.gender, "Male")
        self.assertEqual(dto.city, "İstanbul")
        self.assertEqual(dto.balance, 1234.56)
        self.assertEqual(dto.estimated_salary, 50000.19)
        self.assertEqual(dto.credit_score, 600)
        self.assertEqual(dto.tenure, 0)

    def test_create_dto_rejects_extra_misspelled_field(self):
        with self.assertRaises(ValidationError):
            CustomerCreateRequestDTO(
                tc_no="48291038472",
                first_name="Ahmet",
                last_name="Kaya",
                gender="Male",
                date_of_birth="20-05-1990",
                city="Ankara",
                estimated_salary=40000.0,
                balans=1000.0,
            )

    def test_create_dto_rejects_underage_and_invalid_tc(self):
        with self.assertRaises(ValidationError):
            CustomerCreateRequestDTO(
                tc_no="08291038472",
                first_name="Ahmet",
                last_name="Kaya",
                gender="Male",
                date_of_birth="20-05-1990",
                city="Ankara",
                estimated_salary=40000.0,
            )
        with self.assertRaises(ValidationError):
            CustomerCreateRequestDTO(
                tc_no="48291038472",
                first_name="Genç",
                last_name="Müşteri",
                gender="Male",
                date_of_birth="01-01-2015",
                city="Ankara",
                estimated_salary=40000.0,
            )

    def test_create_dto_rejects_newline_and_tab_in_name(self):
        with self.assertRaises(ValidationError):
            CustomerCreateRequestDTO(
                tc_no="48291038472",
                first_name="Ahmet\nAli",
                last_name="Kaya",
                gender="Male",
                date_of_birth="20-05-1990",
                city="Ankara",
                estimated_salary=40000.0,
            )

    def test_update_dto_rejects_explicit_null_and_extra_field_and_truncates(self):
        with self.assertRaises(ValidationError):
            CustomerUpdateRequestDTO(balance=None)

        with self.assertRaises(ValidationError):
            CustomerUpdateRequestDTO(city="Ankara", balance=None)

        with self.assertRaises(ValidationError):
            CustomerUpdateRequestDTO(balans=500.0)

        valid_update = CustomerUpdateRequestDTO(balance=19.999)
        self.assertEqual(valid_update.balance, 19.99)

    def test_simulation_dto_forbids_extra_fields(self):
        with self.assertRaises(ValidationError):
            PredictSimulationRequestDTO(
                gender="Female",
                city="izmir",
                age=35,
                credit_score=650,
                balance=10000.0,
                tenure=3,
                num_of_products=2,
                is_active_member=True,
                estimated_salary=60000.0,
                extra_field="unexpected",
            )

    def test_login_dto_normalizes_username_and_strips_whitespace(self):
        dto = LoginRequestDTO(username="  Admin  ", password="Secret123!")
        self.assertEqual(dto.username, "admin")
        self.assertEqual(dto.password, "Secret123!")

    def test_login_dto_rejects_blank_or_whitespace_in_username(self):
        with self.assertRaises(ValidationError):
            LoginRequestDTO(username="ad min", password="Secret123!")

        # Pydantic `str_strip_whitespace=True` uçlardaki boşluk/\n'yi temizler;
        # ancak kullanıcı adının ORTASINDAKİ satır sonu veya tamamen boş giriş reddedilir.
        with self.assertRaises(ValidationError):
            LoginRequestDTO(username="ad\nmin", password="Secret123!")

        with self.assertRaises(ValidationError):
            LoginRequestDTO(username="   ", password="Secret123!")

        with self.assertRaises(ValidationError):
            LoginRequestDTO(username="admin", password="Secret123!", role="admin")

    def test_refresh_token_dto_and_login_response_dto(self):
        dto = RefreshTokenRequestDTO(refresh_token="  valid_refresh_token_1234567890  ")
        self.assertEqual(dto.refresh_token, "valid_refresh_token_1234567890")

        for bad_token in ("   ", "kisa", "token with space 1234567890", "token\nnewline1234567890"):
            with self.assertRaises(ValidationError):
                RefreshTokenRequestDTO(refresh_token=bad_token)

        with self.assertRaises(ValidationError):
            RefreshTokenRequestDTO(refresh_token="valid_refresh_token_1234567890", extra="no")

        resp = LoginResponseDTO(
            access_token="access.jwt.token",
            refresh_token="opaque_refresh_token_1234567890",
            expires_in_minutes=15,
            refresh_expires_in_minutes=1440,
            user=UserInfoDTO(user_id=1, username="admin", role="admin"),
        )
        self.assertEqual(resp.token_type, "Bearer")
        self.assertEqual(resp.expires_in_minutes, 15)
        self.assertEqual(resp.refresh_expires_in_minutes, 1440)

    def test_financial_upper_bounds_enforced_across_dtos(self):
        # Tam üst sınır değerleri kabul edilmeli
        valid_create = CustomerCreateRequestDTO(
            tc_no="48291038472",
            first_name="Ahmet",
            last_name="Kaya",
            gender="Male",
            date_of_birth="20-05-1990",
            city="Ankara",
            balance=MAX_BALANCE,
            estimated_salary=MAX_ESTIMATED_SALARY,
        )
        self.assertEqual(valid_create.balance, MAX_BALANCE)
        self.assertEqual(valid_create.estimated_salary, MAX_ESTIMATED_SALARY)

        valid_update = CustomerUpdateRequestDTO(
            balance=MAX_BALANCE,
            estimated_salary=MAX_ESTIMATED_SALARY,
        )
        self.assertEqual(valid_update.balance, MAX_BALANCE)

        valid_sim = PredictSimulationRequestDTO(
            gender="Female",
            city="İzmir",
            age=35,
            credit_score=650,
            balance=MAX_BALANCE,
            tenure=3,
            num_of_products=2,
            is_active_member=True,
            estimated_salary=MAX_ESTIMATED_SALARY,
        )
        self.assertEqual(valid_sim.estimated_salary, MAX_ESTIMATED_SALARY)

        # Üst sınırın 1 kuruş üstü bile tüm giriş DTO'larında reddedilmeli
        with self.assertRaises(ValidationError):
            CustomerCreateRequestDTO(
                tc_no="48291038472",
                first_name="Ahmet",
                last_name="Kaya",
                gender="Male",
                date_of_birth="20-05-1990",
                city="Ankara",
                balance=MAX_BALANCE + 0.01,
                estimated_salary=40000.0,
            )

        with self.assertRaises(ValidationError):
            CustomerUpdateRequestDTO(estimated_salary=MAX_ESTIMATED_SALARY + 0.01)

        with self.assertRaises(ValidationError):
            PredictSimulationRequestDTO(
                gender="Female",
                city="İzmir",
                age=35,
                credit_score=650,
                balance=MAX_BALANCE + 1.0,
                tenure=3,
                num_of_products=2,
                is_active_member=True,
                estimated_salary=MAX_ESTIMATED_SALARY + 1.0,
            )


if __name__ == "__main__":
    unittest.main()
