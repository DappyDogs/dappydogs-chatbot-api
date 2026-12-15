import pytest

from dappydogs_chatbot_api.domain.profile import CatalogStatus
from dappydogs_chatbot_api.normalization.profile_catalogs import MOBILE_PROFILE_CATALOGS
from dappydogs_chatbot_api.normalization.users import LegacyUserProfileFields, UserProfileNormalizer


def test_mobile_catalog_codes_match_the_shared_catalog() -> None:
    catalogs = MOBILE_PROFILE_CATALOGS
    assert set(catalogs.breeds) == set(range(79))
    assert {code: catalogs.breeds[code] for code in (0, 1, 24, 46, 78)} == {
        0: "Otra raza",
        1: "Mestizo",
        24: "Chihuahua",
        46: "Labrador",
        78: "Yorkshire Terrier",
    }
    assert catalogs.genders == {1: "Macho", 2: "Hembra"}
    assert catalogs.sociability[2] == "Sociable (solo con machos)"
    assert catalogs.sociability[3] == "Sociable (solo con hembras)"
    assert catalogs.energy[2] == "Intenso"
    assert catalogs.energy[3] == "Juguetón"


@pytest.mark.parametrize("unknown_code", [None, -1, 999, True])
def test_unknown_breed_and_gender_do_not_get_mobile_defaults(unknown_code: object) -> None:
    profile = UserProfileNormalizer(MOBILE_PROFILE_CATALOGS).normalize(
        document_id="example",
        principal_uid="example",
        fields=LegacyUserProfileFields.from_mapping(
            {"dogBreed": unknown_code, "dogGender": unknown_code}
        ),
    )
    for value in (profile.breed, profile.gender):
        assert value is None or (value.status is CatalogStatus.UNKNOWN and value.label is None)
