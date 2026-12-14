import pytest
from main import api, storage, service
from Src.Core.event_type import event_type
from Src.Core.validator import operation_exception
from Src.Logics.log_service import log_service
from Src.Logics.observer import observer
from Src.Logics.recipe_service import recipe_service


@pytest.fixture
def isolated_recipe_env(tmp_path):
    """Изолированное окружение с подписчиком очистки рецептов и временным логом."""
    previous = list(observer.handlers)
    observer.clear()
    log_file = str(tmp_path / "recipe_cleanup.log")
    cleaner = recipe_service(storage)
    logger = log_service(log_file)
    storage.clear()
    storage.first_start()
    yield cleaner, logger, log_file
    observer.clear()
    for item in previous:
        observer.add(item)


@pytest.fixture
def client():
    """Тестовый HTTP-клиент приложения."""
    with api.test_client() as test_client:
        yield test_client


def test_success_recipe_service_removes_deleted_nomenclature_from_recipes(isolated_recipe_env):
    """
    <summary>Проверка очистки состава рецептов через наблюдателя при удалении номенклатуры.</summary>
    <description>Удаляется номенклатура 'Мясной соус', входящая в полуфабрикат и основное блюдо.</description>
    <expected>Ингредиент удалён из обоих рецептов, вес пересчитан, операции записаны в лог.</expected>
    """
    # Подготовка
    _, logger, log_file = isolated_recipe_env
    sauce = next(n for n in storage.nomenclatures if n.name == "Мясной соус")
    semi_recipe = storage.recipes[0]
    main_recipe = storage.recipes[1]
    semi_count_before = len(semi_recipe.ingredients)
    main_count_before = len(main_recipe.ingredients)

    # Действие
    service.delete("nomenclature", str(sauce.id))

    # Проверки
    assert len(semi_recipe.ingredients) == semi_count_before - 1
    assert len(main_recipe.ingredients) == main_count_before - 1
    assert all(
        ing.nomenclature is None or str(ing.nomenclature.id) != str(sauce.id)
        for recipe in storage.recipes
        for ing in recipe.ingredients
    )
    cleanup_events = [rec for rec in logger.records if rec.event == event_type.recipe_cleanup()]
    assert len(cleanup_events) == 2
    with open(log_file, "r", encoding="utf-8") as file:
        content = file.read()
    assert "recipe_cleanup" in content
    assert "Мясной соус" in content


def test_conflict_reference_service_blocks_delete_nomenclature_in_transactions(isolated_recipe_env):
    """
    <summary>Проверка блокировки удаления номенклатуры, участвующей в складском учете.</summary>
    <description>Попытка удалить 'Говяжьи щеки', по которым есть складские транзакции.</description>
    <expected>Выбрасывается operation_exception, состав рецепта не изменяется.</expected>
    """
    # Подготовка
    _, logger, _ = isolated_recipe_env
    beef = next(n for n in storage.nomenclatures if n.name == "Говяжьи щеки")
    semi_recipe = storage.recipes[0]
    initial_count = len(semi_recipe.ingredients)

    # Действие и Проверки
    with pytest.raises(operation_exception):
        service.delete("nomenclature", str(beef.id))

    assert len(semi_recipe.ingredients) == initial_count
    assert all(rec.event != event_type.recipe_cleanup() for rec in logger.records)


def test_success_api_delete_nomenclature_cleans_recipe_and_logs(isolated_recipe_env, client):
    """
    <summary>Проверка очистки рецепта и логирования при удалении номенклатуры через REST API.</summary>
    <description>Получение рецептов до удаления, DELETE номенклатуры 'Сливочное масло', повторное чтение рецептов.</description>
    <expected>HTTP 200 на всех этапах, номенклатура исчезает из состава рецепта, в логе есть запись recipe_cleanup.</expected>
    """
    # Подготовка
    _, logger, _ = isolated_recipe_env
    butter = next(n for n in storage.nomenclatures if n.name == "Сливочное масло")
    before_resp = client.get("/api/entities/recipe")
    main_before = next(r for r in before_resp.json() if "Дождевая каша" in r["name"])
    count_before = len(main_before["ingredients"])

    # Действие
    delete_resp = client.delete(f"/api/entities/nomenclature/{butter.id}")
    after_resp = client.get("/api/entities/recipe")

    # Проверки
    assert before_resp.status_code == 200
    assert delete_resp.status_code == 200
    assert after_resp.status_code == 200
    main_after = next(r for r in after_resp.json() if "Дождевая каша" in r["name"])
    assert len(main_after["ingredients"]) == count_before - 1
    assert all(ing["name"] != "Сливочное масло" for ing in main_after["ingredients"])
    assert any(rec.event == event_type.recipe_cleanup() for rec in logger.records)