from app.models.car_insurance_policy import CarInsurancePolicy


class CarInsurancePolicyRepositoryMock:
    """Mock implementation of CarInsurancePolicyRepository backed by the car repository mock."""

    def __init__(self, car_repo):
        self.car_repo = car_repo
        self.policies: list[CarInsurancePolicy] = []
        self.locked_cars: list[str] = []
        self._next_id = 1

    def reset(self):
        self.policies = []
        self.locked_cars = []
        self._next_id = 1

    def _link(self, policy: CarInsurancePolicy) -> None:
        policy.insurance_provider = self.car_repo.get_insurance_by_id(policy.insurance_provider_id)

    def get_by_id(self, policy_id: int) -> CarInsurancePolicy | None:
        return next((p for p in self.policies if p.id == policy_id), None)

    def count_for_car(self, car_id: str, *, lock: bool = False) -> int:
        if lock:
            self.locked_cars.append(car_id)
        return sum(1 for p in self.policies if p.car_id == car_id)

    def create(self, policy: CarInsurancePolicy) -> CarInsurancePolicy:
        policy.id = self._next_id
        self._next_id += 1
        self._link(policy)
        self.policies.append(policy)
        self.car_repo.get_by_id(policy.car_id).insurance_policies.append(policy)
        return policy

    def update(self, policy: CarInsurancePolicy) -> CarInsurancePolicy:
        self._link(policy)
        return policy

    def delete(self, policy: CarInsurancePolicy) -> None:
        self.policies = [p for p in self.policies if p.id != policy.id]
        self.car_repo.get_by_id(policy.car_id).insurance_policies.remove(policy)
