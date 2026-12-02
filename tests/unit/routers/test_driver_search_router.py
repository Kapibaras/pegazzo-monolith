from app.enum.balance import SortOrder
from app.enum.crm import DriverSortBy, DriverStatus
from app.models.driver import Driver
from app.utils.driver_folio import build_driver_folio
from tests.mocks.driver_repository_mock import DriverRepositoryMock


def _make_driver(number: int, name: str, surnames: str) -> Driver:
    return Driver(
        id=build_driver_folio(name, surnames, number),
        status=DriverStatus.ACTIVE,
        name=name,
        surnames=surnames,
        archived_at=None,
        deleted_at=None,
    )


class TestDriverSearchPrecedence:
    """Folio and name precedence with folios built by build_driver_folio."""

    def setup_method(self):
        self.repo = DriverRepositoryMock()
        self.repo.drivers = [
            _make_driver(1, "Alberto", "Nuñez Aguilar"),
            _make_driver(2, "Ana", "López Ruiz"),
            _make_driver(3, "Ana", "Torres Vega"),
            _make_driver(4, "Mariana", "Soto Díaz"),
        ]

    def _search(self, text: str) -> list[str]:
        drivers = self.repo.list_drivers(None, text, False, DriverSortBy.NAME, SortOrder.ASC, 50, 0)
        return sorted(d.id for d in drivers)

    def test_name_wins_over_folio_initials(self):
        assert self.repo.drivers[0].id == "CD-ANA-0001"
        assert self._search("ana") == ["CD-ALR-0002", "CD-ATV-0003", "CD-MSD-0004"]

    def test_folio_like_text_matches_folio_first(self):
        assert self._search("CD-ANA") == ["CD-ANA-0001"]

    def test_folio_fragment_with_digits(self):
        assert self._search("0003") == ["CD-ATV-0003"]

    def test_letters_without_name_match_fall_back_to_folio(self):
        assert self._search("ATV") == ["CD-ATV-0003"]

    def test_exact_folio(self):
        assert self._search("cd-msd-0004") == ["CD-MSD-0004"]

    def test_no_match_returns_empty(self):
        assert self._search("zzzz") == []
        assert self.repo.count_drivers(None, "zzzz", False) == 0
