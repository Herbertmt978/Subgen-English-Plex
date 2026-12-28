"""Contracts that keep modular code in packaged and source-bind deployments."""

import ast
import re
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_RUNTIME_IMAGE = (
    "mccloud/subgen@sha256:"
    "128a16bae4f6296fbddd95be3ff47a1c10815fdac6489a66e0b022f2b98c9076"
)
PREVIOUS_RELEASE = "0.5.0"
STABLE_RUNTIME_STATUS_VERSION = "2026.07.1"
RELEASE_H2_HEADINGS = (
    "Why this release exists",
    "Before and now",
    "How the memory limits work",
    "Hardware testing: what is proven so far",
    "Other changes worth knowing",
    "Upgrading and rollback",
    "Before publication",
)
MQTT_ENV_DEFAULTS = {
    "MQTT_INVENTORY_ENABLED": "False",
    "MQTT_HOST": "",
    "MQTT_PORT": "1883",
    "MQTT_USERNAME": "",
    "MQTT_PASSWORD": "",
    "MQTT_CLIENT_ID": "subgen-inventory",
    "MQTT_TOPIC_PREFIX": "subgen",
    "MQTT_DISCOVERY_PREFIX": "homeassistant",
    "MQTT_INVENTORY_NODE_ID": "subgen_inventory",
    "MQTT_INVENTORY_LIBRARY_NAMES": "",
    "MQTT_INVENTORY_SCAN_TIMEOUT_SECONDS": "21600",
}


def _nested_yaml_block(text, *keys):
    lines = text.splitlines()
    start = 0
    end = len(lines)
    for depth, key in enumerate(keys):
        indent = depth * 2
        marker = f"{' ' * indent}{key}:"
        index = next(i for i in range(start, end) if lines[i] == marker)
        start = index + 1
        end = next(
            (
                i
                for i in range(start, end)
                if lines[i].strip()
                and not lines[i].lstrip().startswith("#")
                and len(lines[i]) - len(lines[i].lstrip()) <= indent
            ),
            end,
        )
    return lines[start:end]


def _markdown_section(text, heading_term):
    lines = text.splitlines()
    heading_pattern = re.compile(r"^(#{1,6})\s+(.+)$")
    for index, line in enumerate(lines):
        match = heading_pattern.match(line)
        if match and heading_term.casefold() in match.group(2).casefold():
            level = len(match.group(1))
            end = next(
                (
                    candidate
                    for candidate in range(index + 1, len(lines))
                    if (next_heading := heading_pattern.match(lines[candidate]))
                    and len(next_heading.group(1)) <= level
                ),
                len(lines),
            )
            return "\n".join(lines[index + 1 : end])
    raise AssertionError(f"No Markdown heading contains {heading_term!r}")


def _markdown_exact_section(text, heading):
    lines = text.splitlines()
    heading_pattern = re.compile(r"^(#{1,6})\s+(.+)$")
    for index, line in enumerate(lines):
        match = heading_pattern.match(line)
        if match and match.group(2).casefold() == heading.casefold():
            level = len(match.group(1))
            end = next(
                (
                    candidate
                    for candidate in range(index + 1, len(lines))
                    if (next_heading := heading_pattern.match(lines[candidate]))
                    and len(next_heading.group(1)) <= level
                ),
                len(lines),
            )
            return "\n".join(lines[index + 1 : end])
    raise AssertionError(f"No Markdown heading equals {heading!r}")


def _markdown_h2_headings(text):
    return tuple(line.removeprefix("## ") for line in text.splitlines() if line.startswith("## "))


def _long_volume_entries(text):
    entries = []
    current = None
    in_bind = False
    for line in _nested_yaml_block(text, "services", "subgen", "volumes"):
        stripped = line.strip()
        if stripped.startswith("- "):
            if current is not None:
                entries.append(current)
            current = {}
            in_bind = False
            key, value = stripped.removeprefix("- ").split(":", 1)
            current[key] = value.strip()
            continue
        if current is None or ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        value = value.strip()
        if key == "bind":
            in_bind = True
        elif in_bind and key == "create_host_path":
            current["bind.create_host_path"] = value
        else:
            current[key] = value
    if current is not None:
        entries.append(current)
    return entries


def test_image_copies_subgen_core_package():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    instructions = [line.strip() for line in dockerfile.splitlines() if line.strip()]
    assert "COPY subgen_core /subgen/subgen_core" in instructions


def test_image_applies_reviewed_backend_timing_correction_before_application():
    instructions = (ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines()
    copy = instructions.index("COPY apply_stable_ts_fix.py /subgen/apply_stable_ts_fix.py")
    run = instructions.index("RUN python3 /subgen/apply_stable_ts_fix.py")
    application = instructions.index("COPY subgen_override.py /subgen/subgen.py")
    assert copy < run < application


def test_image_executes_subgen_directly_for_graceful_signal_delivery():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    instructions = [line.strip() for line in dockerfile.splitlines() if line.strip()]

    assert 'CMD ["python3", "-u", "/subgen/subgen.py"]' in instructions
    assert "STOPSIGNAL SIGTERM" in instructions


def test_image_build_context_excludes_nested_python_cache_artifacts():
    dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()

    assert "**/__pycache__" in dockerignore
    assert "**/*.pyc" in dockerignore


def test_image_copies_failure_marker_contract_and_identity_dependency():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    instructions = {line.strip() for line in dockerfile.splitlines() if line.strip()}
    assert "COPY subgen_failure_markers.py /subgen/subgen_failure_markers.py" in instructions
    assert "COPY subgen_ops_safety.py /subgen/subgen_ops_safety.py" in instructions


def test_image_copies_owner_operated_profiler_at_exact_runtime_path():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    instructions = {line.strip() for line in dockerfile.splitlines() if line.strip()}
    assert (
        "COPY profile_model_envelopes.py /subgen/profile_model_envelopes.py"
        in instructions
    )


def test_source_compose_builds_the_verified_upstream_runtime():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")

    build_base = next(
        line.split()[1]
        for line in dockerfile.splitlines()
        if line.strip().upper().startswith("FROM ")
    )
    service = _nested_yaml_block(compose, "services", "subgen")

    assert build_base == UPSTREAM_RUNTIME_IMAGE
    assert "    build:" in service
    assert "      context: ." in service
    assert not any(line.strip().startswith("image: ") for line in service)


def test_upstream_runtime_references_are_immutable_digest_pins():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    references = [
        next(
            line.split()[1]
            for line in dockerfile.splitlines()
            if line.strip().upper().startswith("FROM ")
        ),
    ]

    digest_reference = re.compile(r"mccloud/subgen@sha256:[0-9a-f]{64}")
    assert all(digest_reference.fullmatch(reference) for reference in references)
    assert all(not reference.endswith(":latest") for reference in references)


def test_image_installs_the_optional_mqtt_runtime_dependency():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "python3 -m pip install --no-cache-dir paho-mqtt==2.1.0" in dockerfile
    assert "python -m pip" not in dockerfile


@pytest.mark.parametrize(
    "compose_path",
    ["docker-compose.ghcr.yml", "docker-compose.gpu.yml"],
)
def test_packaged_compose_defaults_to_the_versioned_release_image(compose_path):
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    compose = (ROOT / compose_path).read_text(encoding="utf-8")
    service = _nested_yaml_block(compose, "services", "subgen")
    image = next(
        line.strip().split(maxsplit=1)[1]
        for line in service
        if line.strip().startswith("image: ")
    )

    assert image == (
        "${SUBGEN_IMAGE:-ghcr.io/herbertmt978/"
        f"subgen-english-plex:v{version}}}"
    )


def test_status_route_keeps_stable_overlaid_runtime_version():
    source = (ROOT / "subgen_override.py").read_text(encoding="utf-8")
    version_assignment = re.search(
        r"^subgen_version\s*=\s*['\"](?P<version>[^'\"]+)['\"]",
        source,
        flags=re.MULTILINE,
    )
    status_route = re.search(
        r"@app\.get\(['\"]/status['\"]\)\s*"
        r"def status\(\):(?P<body>.*?)(?=^@app\.)",
        source,
        flags=re.MULTILINE | re.DOTALL,
    )

    assert version_assignment is not None
    assert version_assignment.group("version") == STABLE_RUNTIME_STATUS_VERSION
    assert status_route is not None
    assert '"version": f"Subgen {subgen_version},' in status_route.group("body")


def test_source_compose_mounts_subgen_core_read_only():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    volumes = _nested_yaml_block(compose, "services", "subgen", "volumes")
    assert "      - ./subgen_core:/subgen/subgen_core:ro" in volumes


def test_source_compose_mounts_failure_marker_modules_read_only():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    volumes = _nested_yaml_block(compose, "services", "subgen", "volumes")
    assert (
        "      - ./subgen_failure_markers.py:/subgen/subgen_failure_markers.py:ro"
        in volumes
    )
    assert "      - ./subgen_ops_safety.py:/subgen/subgen_ops_safety.py:ro" in volumes


def test_source_compose_mounts_profiler_at_packaged_path_read_only():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    volumes = _nested_yaml_block(compose, "services", "subgen", "volumes")
    assert (
        "      - ./profile_model_envelopes.py:"
        "/subgen/profile_model_envelopes.py:ro" in volumes
    )


@pytest.mark.parametrize(
    "compose_path",
    ["docker-compose.yml", "docker-compose.ghcr.yml", "docker-compose.gpu.yml"],
)
def test_all_compose_profiles_mount_marker_state_read_only(compose_path):
    compose = (ROOT / compose_path).read_text(encoding="utf-8")
    volumes = _nested_yaml_block(compose, "services", "subgen", "volumes")
    assert (
        "      - ${SUBGEN_STATE_DIR:-./monitor}:/opt/subgen/monitor:ro" in volumes
    )


@pytest.mark.parametrize(
    "compose_path",
    ["docker-compose.yml", "docker-compose.ghcr.yml", "docker-compose.gpu.yml"],
)
def test_all_compose_profiles_enable_marker_skip_with_shared_path(compose_path):
    compose = (ROOT / compose_path).read_text(encoding="utf-8")
    environment = _nested_yaml_block(compose, "services", "subgen", "environment")
    assert "      - SKIP_MARKED_FAILED_FILES=${SKIP_MARKED_FAILED_FILES:-true}" in environment
    assert (
        "      - SUBGEN_FAILURE_MARKER_PATH=/opt/subgen/monitor/"
        "subgen_failure_markers.json" in environment
    )


@pytest.mark.parametrize(
    "compose_path",
    ["docker-compose.yml", "docker-compose.ghcr.yml", "docker-compose.gpu.yml"],
)
def test_all_compose_profiles_expose_startup_scan_with_catch_up_default(compose_path):
    compose = (ROOT / compose_path).read_text(encoding="utf-8")
    environment = _nested_yaml_block(compose, "services", "subgen", "environment")
    assert "      - SKIP_STARTUP_SCAN=${SKIP_STARTUP_SCAN:-False}" in environment


def test_all_compose_profiles_expose_exact_optional_mqtt_defaults():
    expected_assignments = {
        f"- {key}=${{{key}:-{default}}}"
        for key, default in MQTT_ENV_DEFAULTS.items()
    }
    assignments_by_profile = {}

    for compose_path in (
        "docker-compose.yml",
        "docker-compose.ghcr.yml",
        "docker-compose.gpu.yml",
    ):
        compose = (ROOT / compose_path).read_text(encoding="utf-8")
        environment = _nested_yaml_block(compose, "services", "subgen", "environment")
        mqtt_assignments = [
            line.strip() for line in environment if line.strip().startswith("- MQTT_")
        ]
        mqtt_keys = [
            assignment.removeprefix("- ").split("=", 1)[0]
            for assignment in mqtt_assignments
        ]

        assert len(mqtt_keys) == len(set(mqtt_keys)), (
            f"{compose_path} contains a duplicate MQTT environment key"
        )
        assert set(mqtt_assignments) == expected_assignments
        assignments_by_profile[compose_path] = set(mqtt_assignments)

    assert len({frozenset(value) for value in assignments_by_profile.values()}) == 1


def test_env_example_documents_every_mqtt_default_exactly_once():
    mqtt_assignments = [
        line
        for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
        if line.startswith("MQTT_")
    ]
    mqtt_keys = [assignment.split("=", 1)[0] for assignment in mqtt_assignments]
    actual_defaults = dict(assignment.split("=", 1) for assignment in mqtt_assignments)

    assert len(mqtt_keys) == len(set(mqtt_keys)), (
        ".env.example contains a duplicate MQTT environment key"
    )
    assert actual_defaults == MQTT_ENV_DEFAULTS


@pytest.mark.parametrize(
    "compose_path",
    ["docker-compose.yml", "docker-compose.ghcr.yml", "docker-compose.gpu.yml"],
)
def test_all_compose_profiles_expose_v0_5_resource_defaults(compose_path):
    compose = (ROOT / compose_path).read_text(encoding="utf-8")
    environment = _nested_yaml_block(compose, "services", "subgen", "environment")
    expected = {
        "      - WHISPER_MODEL=${WHISPER_MODEL:-auto}",
        "      - SUBGEN_ACTIVITY=${SUBGEN_ACTIVITY:-balanced}",
        "      - SUBGEN_RUN_MODE=${SUBGEN_RUN_MODE:-adaptive}",
        "      - SEGMENTATION_ENABLED=${SEGMENTATION_ENABLED:-True}",
        "      - SEGMENTATION_CHUNK_MINUTES=${SEGMENTATION_CHUNK_MINUTES:-auto}",
        "      - MEMORY_PRESSURE_YIELD=${MEMORY_PRESSURE_YIELD:-True}",
        "      - MEMORY_PRESSURE_RESERVE_GIB=${MEMORY_PRESSURE_RESERVE_GIB:-auto}",
        "      - PRIORITY_PRESSURE_FILE=${PRIORITY_PRESSURE_FILE:-}",
        "      - GPU_MEMORY_RESERVE_GIB=${GPU_MEMORY_RESERVE_GIB:-auto}",
        "      - CANONICAL_SHARED_CUDA=${CANONICAL_SHARED_CUDA:-False}",
        "      - MODEL_ENVELOPE_CATALOG=${MODEL_ENVELOPE_CATALOG:-/opt/subgen/model-envelopes/catalog.json}",
        "      - MODEL_ENVELOPE_IDENTITY=${MODEL_ENVELOPE_IDENTITY:-/opt/subgen/model-envelopes/image-identity.json}",
    }
    assert expected.issubset(environment)


@pytest.mark.parametrize(
    "compose_path",
    ["docker-compose.yml", "docker-compose.ghcr.yml", "docker-compose.gpu.yml"],
)
def test_all_compose_profiles_keep_public_resource_boundaries(compose_path):
    compose = (ROOT / compose_path).read_text(encoding="utf-8")
    service = _nested_yaml_block(compose, "services", "subgen")
    environment = _nested_yaml_block(compose, "services", "subgen", "environment")

    assert "    extends:" in service
    assert "      file: .subgen-capacity.yml" in service
    assert "      service: subgen-capacity" in service
    assert "    mem_limit:" not in service
    assert "    memswap_limit:" not in service
    assert "    oom_score_adj:" not in service
    assert "    mem_reservation:" not in service
    assert "    oom_kill_disable:" not in service
    assert "      - CONCURRENT_TRANSCRIPTIONS=1" in environment


@pytest.mark.parametrize(
    "compose_path",
    ["docker-compose.yml", "docker-compose.ghcr.yml", "docker-compose.gpu.yml"],
)
def test_base_compose_profiles_do_not_bind_host_model_envelope_evidence(compose_path):
    compose = (ROOT / compose_path).read_text(encoding="utf-8")
    volumes = _nested_yaml_block(compose, "services", "subgen", "volumes")
    joined = "\n".join(volumes)

    assert "/var/lib/subgen/model-envelopes" not in joined
    assert "/opt/subgen/model-envelopes" not in joined


@pytest.mark.parametrize(
    "compose_path",
    ["docker-compose.yml", "docker-compose.ghcr.yml", "docker-compose.gpu.yml"],
)
def test_base_compose_profiles_do_not_bind_optional_priority_signal(compose_path):
    compose = (ROOT / compose_path).read_text(encoding="utf-8")
    volumes = "\n".join(_nested_yaml_block(compose, "services", "subgen", "volumes"))

    assert "/run/subgen-priority" not in volumes


def test_priority_overlay_binds_only_parent_read_only_without_host_path_creation():
    overlay = (ROOT / "docker-compose.priority-pressure.yml").read_text(
        encoding="utf-8"
    )
    environment = _nested_yaml_block(overlay, "services", "subgen", "environment")
    entries = _long_volume_entries(overlay)

    assert environment == [
        "      - PRIORITY_PRESSURE_FILE=${PRIORITY_PRESSURE_FILE:-/run/subgen-priority/pressure.json}"
    ]
    assert entries == [
        {
            "type": "bind",
            "source": "/run/subgen-priority",
            "target": "/run/subgen-priority",
            "read_only": "true",
            "bind.create_host_path": "false",
        }
    ]
    assert "source: /run/subgen-priority/pressure.json" not in overlay


def test_model_envelope_overlay_binds_exact_artifacts_without_host_path_creation():
    overlay = (ROOT / "docker-compose.model-envelopes.yml").read_text(
        encoding="utf-8"
    )
    entries = _long_volume_entries(overlay)
    expected = (
        (
            "/var/lib/subgen/model-envelopes/v1",
            "/opt/subgen/model-envelopes",
        ),
        (
            "/var/lib/subgen/model-envelopes/v1/catalog.json",
            "/opt/subgen/model-envelopes/catalog.json",
        ),
        (
            "/var/lib/subgen/model-envelopes/v1/image-identity.json",
            "/opt/subgen/model-envelopes/image-identity.json",
        ),
    )

    assert tuple(
        (entry.get("source"), entry.get("target")) for entry in entries
    ) == expected
    for entry in entries:
        assert entry.get("type") == "bind"
        assert entry.get("read_only") == "true"
        assert entry.get("bind.create_host_path") == "false"


@pytest.mark.parametrize(
    ("compose_path", "expected_delay"),
    [
        ("docker-compose.yml", "60"),
        ("docker-compose.ghcr.yml", "60"),
        ("docker-compose.gpu.yml", "300"),
    ],
)
def test_model_cleanup_delay_uses_profile_default_when_example_is_blank(
    compose_path,
    expected_delay,
):
    example_lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    compose = (ROOT / compose_path).read_text(encoding="utf-8")
    environment = _nested_yaml_block(compose, "services", "subgen", "environment")

    assert "MODEL_CLEANUP_DELAY=" in example_lines
    assert (
        f"      - MODEL_CLEANUP_DELAY=${{MODEL_CLEANUP_DELAY:-{expected_delay}}}"
        in environment
    )


@pytest.mark.parametrize(
    "workflow_path",
    [".github/workflows/test.yml", ".github/workflows/publish-ghcr.yml"],
)
def test_github_workflows_are_manual_only(workflow_path):
    workflow = (ROOT / workflow_path).read_text(encoding="utf-8")
    triggers = [line.strip() for line in _nested_yaml_block(workflow, "on") if line.strip()]
    assert triggers == ["workflow_dispatch:"]


def test_release_version_is_0_5_1():
    assert (ROOT / "VERSION").read_text(encoding="utf-8").strip() == "0.5.1"


@pytest.mark.parametrize("path", ["README.md", "docs/CONFIGURATION.md"])
def test_public_docs_cover_direct_file_standalone_mode(path):
    text = (ROOT / path).read_text(encoding="utf-8")
    section = _markdown_section(text, "standalone")
    assert "TRANSCRIBE_FOLDERS" in section
    assert "MONITOR" in section
    assert "Plex" in section
    assert any(term in section.casefold() for term in ("optional", "without", "not require"))

    assignments = re.findall(r"^TRANSCRIBE_FOLDERS=(.+)$", section, flags=re.MULTILINE)
    assert any(
        "|" not in value
        and any(extension in value.casefold() for extension in (".mkv", ".mp4", ".mov"))
        for value in assignments
    )
    assert any("|" in value for value in assignments)


def test_readme_source_map_names_subgen_core():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "`subgen_core/`" in readme


def test_readme_quick_start_uses_runnable_missing_evidence_base_profile():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    quick_start = _markdown_section(readme, "Quick start")

    assert "/var/lib/subgen/model-envelopes" not in quick_start
    assert "docker-compose.model-envelopes.yml" not in quick_start
    assert "docker compose -f docker-compose.ghcr.yml config --quiet" in quick_start
    assert "docker compose -f docker-compose.ghcr.yml up -d" in quick_start


def test_readme_separates_public_fallbacks_from_frigate_shared_gpu_policy():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    hardware = _markdown_section(readme, "Model and hardware")
    frigate = _markdown_section(readme, "Sharing a GPU with Frigate")

    for capacity in ("4 GiB", "6 GiB", "9 GiB"):
        assert capacity in hardware
    assert "fallback" in hardware.casefold()
    assert "ModelEnvelope" in hardware
    assert "large-v3" in hardware
    assert "never silently downgraded" in hardware
    assert "not the public hardware recommendation" in frigate
    assert "GPU_MEMORY_RESERVE_GIB" in frigate
    assert "auto" in frigate
    assert "CANONICAL_SHARED_CUDA=True" in frigate
    assert "SEGMENTATION_CHUNK_MINUTES=5" in frigate
    assert "configure_capacity.py" in frigate
    assert "earlier runtime does not count" in frigate


def test_contributor_compile_check_covers_subgen_core():
    contributing = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    commands = [
        line.strip()
        for line in contributing.splitlines()
        if line.strip().startswith("python -m compileall")
    ]
    assert any("subgen_core" in command.split() for command in commands)
    assert any("subgen_failure_markers.py" in command.split() for command in commands)
    assert any("profile_model_envelopes.py" in command.split() for command in commands)
    assert any("monitor_frigate_priority.py" in command.split() for command in commands)


def test_contributing_validates_every_base_with_and_without_evidence_overlay():
    contributing = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    overlay = "docker-compose.model-envelopes.yml"

    for base in (
        "docker-compose.yml",
        "docker-compose.gpu.yml",
        "docker-compose.ghcr.yml",
    ):
        assert f"docker compose -f {base} config --quiet" in contributing
        assert (
            f"docker compose -f {base} -f {overlay} config --quiet"
            in contributing
        )
        assert (
            f"docker compose -f {base} -f docker-compose.priority-pressure.yml config --quiet"
            in contributing
        )
    assert (
        "docker compose -f docker-compose.gpu.yml "
        "-f docker-compose.model-envelopes.yml "
        "-f docker-compose.priority-pressure.yml config --quiet"
    ) in contributing


def test_public_environment_defaults_share_marker_state():
    environment = (ROOT / ".env.example").read_text(encoding="utf-8")
    lines = environment.splitlines()
    assert "SUBGEN_STATE_DIR=./monitor" in lines
    assert "SKIP_STARTUP_SCAN=False" in lines
    assert "SKIP_MARKED_FAILED_FILES=true" in lines
    assert "MQTT_INVENTORY_ENABLED=False" in lines
    assert "MQTT_INVENTORY_LIBRARY_NAMES=" in lines
    assert "MQTT_INVENTORY_SCAN_TIMEOUT_SECONDS=21600" in lines
    assert "WHISPER_MODEL=auto" in lines
    assert "SEGMENTATION_ENABLED=True" in lines
    assert "SEGMENTATION_CHUNK_MINUTES=auto" in lines
    assert "MEMORY_PRESSURE_YIELD=True" in lines
    assert "MEMORY_PRESSURE_RESERVE_GIB=auto" in lines
    assert "PRIORITY_PRESSURE_FILE=" in lines
    assert "GPU_MEMORY_RESERVE_GIB=auto" in lines
    assert "MODEL_ENVELOPE_CATALOG=/opt/subgen/model-envelopes/catalog.json" in lines
    assert (
        "MODEL_ENVELOPE_IDENTITY=/opt/subgen/model-envelopes/image-identity.json"
        in lines
    )

    monitor_environment = (ROOT / "monitor.env.example").read_text(encoding="utf-8")
    assert "AUTO_MARK_FAILED_FILES=true" in monitor_environment.splitlines()
    assert "AUTO_MARK_MIN_FAILURES=1" in monitor_environment.splitlines()
    assert "AUTO_DELETE_INVALID_MEDIA=false" in monitor_environment.splitlines()
    assert "AUTO_DELETE_FAILED_FILES=false" in monitor_environment.splitlines()
    assert "AUTO_DELETE_MIN_FAILURES=1" in monitor_environment.splitlines()
    assert "SUBGEN_REPAIR_ACTION=report" in monitor_environment.splitlines()

    priority_environment = (ROOT / "priority-monitor.env.example").read_text(
        encoding="utf-8"
    )
    priority_lines = priority_environment.splitlines()
    assert "FRIGATE_PRIORITY_SIGNAL_FILE=/run/subgen-priority/pressure.json" in priority_lines
    assert "FRIGATE_PRIORITY_ORIGIN=http://127.0.0.1:5000" in priority_lines
    assert "OLLAMA_PRIORITY_ORIGIN=http://127.0.0.1:11434" not in priority_lines
    assert "# OLLAMA_PRIORITY_ORIGIN=http://127.0.0.1:11434" in priority_lines
    assert (
        "FRIGATE_PRIORITY_POLICY_FILE=/var/lib/subgen-priority/private/"
        "frigate-priority-policy.json"
    ) in priority_lines
    assert "FRIGATE_PRIORITY_POLICY_SHA256=" in priority_lines


def test_source_install_docs_require_rebuilding_optional_runtime_dependencies():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    install = (ROOT / "docs" / "INSTALL.md").read_text(encoding="utf-8")

    assert "docker compose up -d --build" in readme
    assert "docker compose up -d --build" in install


def test_priority_monitor_private_environment_is_ignored_and_not_built():
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "priority-monitor.env" in gitignore
    assert "priority-monitor.env" in dockerignore
    for ignored in (
        "*frigate-priority-policy*.json",
        "*priority-policy-draft*.json",
        "*private-policy-draft*.json",
    ):
        assert ignored in gitignore
        assert ignored in dockerignore
    assert "monitor_frigate_priority.py" not in dockerfile


def test_priority_monitor_unit_is_owner_only_low_priority_and_docker_independent():
    unit = (ROOT / "systemd" / "subgen-priority-monitor.service").read_text(
        encoding="utf-8"
    )

    for required in (
        "EnvironmentFile=/opt/subgen/priority-monitor.env",
        "UMask=0077",
        "RuntimeDirectory=subgen-priority",
        "RuntimeDirectoryMode=0700",
        "RuntimeDirectoryPreserve=yes",
        "Before=docker.service",
        "ExecStart=/usr/bin/python3 /opt/subgen/monitor_frigate_priority.py",
        "Restart=always",
        "Nice=19",
        "CPUWeight=1",
        "IOWeight=1",
    ):
        assert required in unit.splitlines()
    assert "SupplementaryGroups=docker" not in unit
    assert "Requires=docker.service" not in unit


def test_priority_documentation_preserves_optional_fail_closed_boundary():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    configuration = (ROOT / "docs" / "CONFIGURATION.md").read_text(encoding="utf-8")
    install = (ROOT / "docs" / "INSTALL.md").read_text(encoding="utf-8")
    migration = (ROOT / "docs" / "MIGRATION.md").read_text(encoding="utf-8")
    combined = "\n".join((readme, configuration, install, migration))

    for document in (readme, configuration, install, migration):
        assert "PRIORITY_PRESSURE_FILE" in document
    assert "docker-compose.priority-pressure.yml" in combined
    assert "FRIGATE_PRIORITY_SIGNAL_FILE" in combined
    assert "fail-closed" in combined.casefold()
    assert re.search(r"\bmode(?:-| )`0700`", combined)
    assert re.search(r"\bmode(?:-| )`0600`", combined)
    assert "Before=docker.service" in combined
    assert "custom or rootless" in combined
    assert "/var/lib/subgen-priority/private" in combined
    assert "/opt/subgen/private" not in combined


def test_priority_policy_documentation_marks_fixed_schema_constants():
    configuration = (ROOT / "docs" / "CONFIGURATION.md").read_text(
        encoding="utf-8"
    )

    assert "fixed v0.5 schema constants" in configuration
    assert "`detection_fps_limit=80.0`" in configuration
    assert "`source_max_age_seconds=30`" in configuration


def test_upgrade_preserves_selected_base_and_active_overlays():
    install = (ROOT / "docs" / "INSTALL.md").read_text(encoding="utf-8")
    upgrade = _markdown_exact_section(install, "Upgrade")

    assert "git fetch --tags --prune origin" in upgrade
    assert "git switch --detach v0.5.1" in upgrade
    assert "compose_args=(-f docker-compose.ghcr.yml)" in upgrade
    assert "compose_args=(-f docker-compose.gpu.yml)" in upgrade
    assert "compose_args=(-f docker-compose.yml)" in upgrade
    assert "compose_args+=(-f docker-compose.model-envelopes.yml)" in upgrade
    assert "compose_args+=(-f docker-compose.priority-pressure.yml)" in upgrade
    assert 'docker compose "${compose_args[@]}" config --quiet' in upgrade
    assert 'docker compose "${compose_args[@]}" pull' in upgrade
    assert 'docker compose "${compose_args[@]}" up -d' in upgrade
    assert "git pull" not in upgrade


def test_release_metadata_matches_version():
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    release_notes = (ROOT / "docs" / f"RELEASE_NOTES_{version}.md").read_text(
        encoding="utf-8"
    )

    assert f"## [{version}]" in changelog
    assert f"compare/v{PREVIOUS_RELEASE}...v{version}" in changelog
    assert release_notes.startswith(f"# Subgen English for Plex {version}\n")
    for heading in ("Back up", "Upgrading", "Rollback", "Before publication"):
        assert heading.casefold() in release_notes.casefold()


def test_release_notes_are_human_facing_and_compare_supported_releases():
    notes = (ROOT / "docs" / "RELEASE_NOTES_0.5.0.md").read_text(
        encoding="utf-8"
    )
    comparison = _markdown_section(notes, "Before and now")
    for version in ("0.4.0", "0.4.1", "0.5.0"):
        assert version in comparison
    assert "five and thirty minutes" in notes
    assert "shrink its weights" in notes
    assert "off by default" in notes
    assert "stays fixed" in notes
    assert "three healthy completed" in notes
    assert "optional failure monitor" in notes
    assert "not GitHub-hosted" in notes
    assert "72-hour" in notes
    assert "AUTO_DELETE_INVALID_MEDIA" in notes
    assert "Set both to false" in notes
    assert "first qualifying terminal failure" in notes


def test_release_notes_distinguish_physical_evidence_and_limitations():
    notes = (ROOT / "docs" / "RELEASE_NOTES_0.5.0.md").read_text(
        encoding="utf-8"
    )
    intro = _markdown_section(notes, "Why this release exists")
    assert "one manageable section at a time" in intro
    assert "does\nnot keep the whole decoded soundtrack" in intro
    assert "model's\nown memory requirements" in intro
    assert _markdown_h2_headings(notes) == RELEASE_H2_HEADINGS
    assert "3,155 Linux tests and 3,059 Windows tests" in notes
    assert "All six activity/run combinations completed pressure recovery" in notes
    assert "nominal 4 GiB VM" in notes
    assert "tiny/int8 and generated speech" in notes
    assert "do not qualify every model or GPU combination" in notes
    assert "SUBGEN_ACTIVITY=passive|balanced|max" in notes
    assert "SUBGEN_RUN_MODE=adaptive|dedicated" in notes
    hardware = _markdown_section(notes, "Hardware testing: what is proven so far")
    assert "experimental" in hardware
    assert "CPU success" in hardware
    assert "not an iGPU test" in hardware
    assert "three cold tiny calibrations" in hardware
    assert "normal 610-second folder scan" in hardware
    assert "101 cues and translation 92" in hardware
    assert "unexplained workstation restart" in hardware
    assert "physical" in notes
    assert "synthetic policy tests" in hardware
    assert "Ashby" not in notes


@pytest.mark.parametrize(
    ("unit_path", "expected_description"),
    [
        (
            "systemd/subgen-repair.service",
            "Description=Report Subgen repeated-crash candidates without deleting media",
        ),
        (
            "systemd/subgen-repair.timer",
            "Description=Run Subgen repeated-crash reporting periodically",
        ),
    ],
)
def test_repair_units_use_approved_report_only_descriptions(
    unit_path,
    expected_description,
):
    lines = (ROOT / unit_path).read_text(encoding="utf-8").splitlines()
    assert lines[1] == expected_description


def test_adr_and_index_record_marker_registry_decision():
    adr_path = ROOT / "docs" / "aegis" / "adr" / "0001-generation-bound-failure-marker-registry.md"
    index = (ROOT / "docs" / "aegis" / "INDEX.md").read_text(encoding="utf-8")

    assert adr_path.is_file()
    assert "Status: Accepted" in adr_path.read_text(encoding="utf-8")
    assert "adr/0001-generation-bound-failure-marker-registry.md" in index


def test_proposed_v0_5_adr_is_indexed_without_premature_acceptance():
    adr_path = (
        ROOT
        / "docs"
        / "aegis"
        / "adr"
        / "0002-memory-aware-segmented-transcription.md"
    )
    index = (ROOT / "docs" / "aegis" / "INDEX.md").read_text(encoding="utf-8")
    adr = adr_path.read_text(encoding="utf-8")

    assert "Status: Proposed" in adr
    assert "Status: Accepted" not in adr
    assert "adr/0002-memory-aware-segmented-transcription.md" in index
    assert "acceptance pending" in index.casefold()


def test_contributing_requires_local_or_test_machine_verification():
    contributing = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "GitHub-hosted runners are disabled" in contributing
    assert "separate test machine" in contributing
    assert "no other user" in contributing
    assert "not dispatched for v0.5.0" in contributing
    assert "image publication" in contributing


@pytest.mark.parametrize(
    "filename", ["subgen_override.py", "profile_model_envelopes.py"]
)
def test_numpy_huge_page_requests_are_off_before_anything_can_import_numpy(filename):
    source = (ROOT / filename).read_text(encoding="utf-8")
    setting = 'os.environ.setdefault("NUMPY_MADVISE_HUGEPAGE", "0")'

    assert source.count(setting) == 1
    earlier = ast.parse(source[: source.index(setting)])
    imported = {
        name.split(".")[0]
        for node in ast.walk(earlier)
        for name in (
            [alias.name for alias in node.names]
            if isinstance(node, ast.Import)
            else [node.module] if isinstance(node, ast.ImportFrom) else []
        )
    }
    assert "os" in imported
    assert imported <= sys.stdlib_module_names
