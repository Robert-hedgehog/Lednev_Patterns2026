from typing import Callable, Dict
from Src.Core.abstract_observable import abstract_observable
from Src.Core.event_type import event_type
from Src.Core.validator import validator
from Src.Logics.observer import observer
from Src.Logics.storage_manager import storage_manager


class recipe_service(abstract_observable):
    """Сервис обработки событий рецептов на базе шаблона наблюдатель."""

    def __init__(self, storage: storage_manager = None) -> None:
        """Инициализация сервиса очистки рецептов и подписка на события."""
        self.__storage = storage or storage_manager()
        self.__event_handlers: Dict[str, Callable[[dict], None]] = {
            event_type.crud_delete(): self.__handle_crud_delete,
        }
        self.__delete_handlers: Dict[str, Callable[[dict], None]] = {
            storage_manager.nomenclature_key(): self.__cleanup_nomenclature_from_recipes,
        }
        observer.add(self)

    def handler(self, event: str, params: object = None) -> None:
        """Обработка входящего системного события."""
        validator.validate(event, str)
        action = self.__event_handlers.get(event)
        if action is not None and hasattr(params, "get"):
            action(params)

    def __handle_crud_delete(self, params: dict) -> None:
        """Маршрутизация события удаления по ключу доменной модели."""
        model_key = params.get("model_key")
        action = self.__delete_handlers.get(model_key)
        if action is not None:
            action(params)

    def __cleanup_nomenclature_from_recipes(self, params: dict) -> None:
        """Удаление номенклатуры из состава всех рецептов с логированием."""
        nomenclature_id = str(params.get("id", "")).strip()
        nomenclature_name = str(params.get("name", "")).strip()
        if not nomenclature_id:
            return

        changed = False
        for recipe in self.__storage.recipes:
            to_remove = [
                ing for ing in recipe.ingredients
                if ing.nomenclature is not None and str(ing.nomenclature.id) == nomenclature_id
            ]
            for ing in to_remove:
                recipe.remove_ingredient(ing)
                changed = True
                observer.create(
                    event_type.recipe_cleanup(),
                    {
                        "recipe_id": str(recipe.id),
                        "recipe_name": recipe.name,
                        "nomenclature_id": nomenclature_id,
                        "nomenclature_name": nomenclature_name or ing.name,
                    },
                )

        if changed:
            self.__storage.touch_version()