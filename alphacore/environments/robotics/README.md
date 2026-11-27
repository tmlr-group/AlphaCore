# Robotics Environment Contracts

Policy-free robot capabilities, transport-independent data records, and backend
primitives shared across AlphaCore, AlphaApollo, and AlphaDiana.

## Module map

- `schemas.py`: thin stable import facade for all transport-independent robotics
  records and projection functions; implementations live in `_schemas/`:
  - `_schemas/validation.py`: JSON/sequence/numeric/artifact-ref boundary
    validation and freezing primitives plus `simulator_json_value`.
  - `_schemas/actions.py`: action space layouts (`RobotActionComponent`,
    `RobotActionLayout`), capability matching (`RobotActionCapabilities`,
    `RobotActionRequirements`, `ActionCapabilityMatch`), and `RobotAction`.
  - `_schemas/records.py`: backend-level transport records
    (`EpisodeResetContext`, `RobotTask`, `RobotObservation`,
    `RobotGroundedPoint`, `RobotResetResult`, `RobotTransition`).
  - `_schemas/public.py`: provider-neutral public DTOs (`RobotCameraRole`,
    `RobotImageOrientation`, `PublicRobotRGBView`,
    `PublicRobotProprioception`, `PublicRobotArmState`,
    `PublicRobotObservation`, `RobotEpisodeStatus`, `PublicRobotResetResult`,
    `PublicRobotTransition`).
  - `_schemas/projection.py`: deterministic camera aliasing
    (`public_camera_name_map`) and private-to-public observation projection
    (`to_public_robot_observation`).
- `protocol.py`: structural protocols (`RobotBackend`, `RobotEpisode`,
  `RobotInspectionEpisode`, `RobotGeometryBackend`) and action capability
  matching.
- `geometry.py`, `imaging.py`, `orientation.py`, `png_pipeline.py`: metric depth
  back-projection, RGB encoding/orientation transforms, and image pipelines.
- `mujoco.py`, `compiled_model_cache.py`, `remote.py`, `recording.py`,
  `sources.py`: backend runtime helpers, remote transport, trajectory
  recording, and third-party source path resolution.

## Dependency invariant

`_schemas/` forms a strict acyclic DAG with no back-edge to `schemas.py`:

```text
validation -> actions
validation -> records  \
                        -> projection
validation -> public   /
```
