# -*- coding: utf-8 -*-
"""任务声明完整性和目录生成测试。"""
import dataclasses
import json
import unittest

from coinpilot.apps.base import AppProfile
from coinpilot.apps.registry import get_app, list_apps
from coinpilot.tasks.catalog import (build_catalog, get_declaration,
                                     validate_task_params)
from coinpilot.tasks.declaration import (ParamSpec, TaskCatalogError,
                                         TaskDeclaration)
from coinpilot.tasks.spec import TaskSpec


class _DummyTask:
    def __init__(self, value=1):
        self.value = value


class TaskCatalogTest(unittest.TestCase):
    def test_all_registered_tasks_have_declarations(self):
        catalog = build_catalog()
        self.assertEqual(catalog["schema"], 1)
        self.assertEqual(len(catalog["version"]), 64)
        apps = {app["key"]: app for app in catalog["apps"]}
        self.assertEqual(set(apps), {"kuaishou", "hema"})
        self.assertEqual(len(apps["kuaishou"]["tasks"]), 15)
        self.assertEqual(len(apps["hema"]["tasks"]), 5)

        for profile in list_apps():
            entries = {task["key"]: task for task in apps[profile.key]["tasks"]}
            self.assertEqual(set(entries), set(profile.tasks))
            for key, spec in profile.tasks.items():
                declaration = get_declaration(profile, key)
                entry = entries[key]
                self.assertEqual(entry["label"], spec.label)
                self.assertTrue(entry["description"].strip())
                self.assertEqual(entry["resume_policy"], spec.resume_policy)
                self.assertFalse(entry["auto_retry"])
                self.assertEqual(
                    [param["name"] for param in entry["params"]],
                    list(declaration.param_names))
                for param in entry["params"]:
                    self.assertTrue(param["label"].strip())
                    self.assertTrue(param["description"].strip())
                    self.assertIsNotNone(param["default"])

    def test_declared_defaults_match_task_implementation(self):
        for profile in list_apps():
            for key, spec in profile.tasks.items():
                task = spec.build({})
                declaration = get_declaration(profile, key)
                for param in declaration.params:
                    self.assertTrue(
                        hasattr(task, param.name),
                        f"{profile.key}/{key}.{param.name} 未写入任务属性")
                    self.assertEqual(
                        getattr(task, param.name), param.default,
                        f"{profile.key}/{key}.{param.name} 默认值不一致")

    def test_catalog_is_json_serializable_and_stable(self):
        first = build_catalog()
        second = build_catalog()
        self.assertEqual(first, second)
        text = json.dumps(first, ensure_ascii=False)
        self.assertIn("搜索赚金币", text)
        self.assertIn("看剧任务", text)

    def test_digest_changes_when_declaration_changes(self):
        profile = get_app("kuaishou")
        base = build_catalog([profile])["version"]
        changed = dataclasses.replace(
            get_declaration(profile, "watch-video"), revision=2)
        declarations = dict(profile.task_declarations)
        declarations["watch-video"] = changed
        with_revision = build_catalog(
            [dataclasses.replace(profile,
                                 task_declarations=declarations)])["version"]
        self.assertNotEqual(base, with_revision)

        changed_default = dataclasses.replace(
            get_declaration(profile, "search-coin"),
            params=tuple(
                dataclasses.replace(param, default=9)
                if param.name == "max_rounds" else param
                for param in get_declaration(
                    profile, "search-coin").params
            ),
        )
        declarations = dict(profile.task_declarations)
        declarations["search-coin"] = changed_default
        with_default = build_catalog(
            [dataclasses.replace(profile,
                                 task_declarations=declarations)])["version"]
        self.assertNotEqual(base, with_default)

    def test_validate_params_uses_declaration_rules(self):
        app = get_app("kuaishou")
        self.assertEqual(
            validate_task_params(app, "search-coin",
                                 {"max_rounds": 3}),
            {"max_rounds": 3})
        # 别名解析到规范任务键；None 表示使用默认值。
        self.assertEqual(
            validate_task_params(app, "搜索", {"max_rounds": None}),
            {"max_rounds": None})

        invalid = [
            {"unknown": 1},
            {"max_rounds": True},
            {"max_rounds": "3"},
            {"max_rounds": -1},
        ]
        for params in invalid:
            with self.subTest(params=params):
                with self.assertRaises(TaskCatalogError):
                    validate_task_params(app, "search-coin", params)

        with self.assertRaises(TaskCatalogError):
            validate_task_params(app, "watch-video", {"like_prob": 1.5})
        with self.assertRaises(TaskCatalogError):
            validate_task_params(get_app("hema"), "watch-drama",
                                 {"min_samples": 1})

    def test_choices_and_string_types(self):
        spec = ParamSpec("mode", "string", "模式", "测试模式",
                         default="a", choices=("a", "b"))
        declaration = TaskDeclaration(
            key="demo", label="演示", description="演示任务",
            params=(spec,))
        self.assertEqual(declaration.validate({"mode": "b"}), {"mode": "b"})
        with self.assertRaises(TaskCatalogError):
            declaration.validate({"mode": "c"})
        with self.assertRaises(TaskCatalogError):
            declaration.validate({"mode": 1})

    def test_missing_or_mismatched_declaration_is_rejected(self):
        no_decl = AppProfile(
            key="demo", label="演示", package="com.example.demo",
            tasks={"task": TaskSpec("task", "任务", _DummyTask)})
        with self.assertRaisesRegex(TaskCatalogError, "缺少任务声明"):
            build_catalog([no_decl])

        wrong_param = AppProfile(
            key="demo", label="演示", package="com.example.demo",
            tasks={"task": TaskSpec("task", "任务", _DummyTask)},
            task_declarations={
                "task": TaskDeclaration(
                    key="task", label="任务", description="测试",
                    params=(ParamSpec("other", "int", "其他", "其他参数",
                                      default=1),)),
            })
        with self.assertRaisesRegex(TaskCatalogError, "缺少参数"):
            build_catalog([wrong_param])

        extra_decl = AppProfile(
            key="demo", label="演示", package="com.example.demo",
            tasks={"task": TaskSpec("task", "任务", _DummyTask)},
            task_declarations={
                "task": TaskDeclaration(
                    key="task", label="任务", description="测试",
                    params=(ParamSpec("value", "int", "值", "测试值",
                                      default=1),)),
                "ghost": TaskDeclaration(
                    key="ghost", label="不存在的任务", description="测试"),
            })
        with self.assertRaisesRegex(TaskCatalogError, "未知任务"):
            build_catalog([extra_decl])


if __name__ == "__main__":
    unittest.main()
