import React, { useEffect, useMemo, useRef, useState } from "react";
import { Canvas, ThreeEvent, useThree } from "@react-three/fiber";
import { GizmoHelper, GizmoViewport, Html, OrbitControls } from "@react-three/drei";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import type { BoundingBox, GeometricElement, StepInspectionResult } from "../types/cad";

interface Viewport3DProps {
  originalGlbUrl: string;
  partGlbUrl: string | null;
  partHasInterference: boolean;
  inspection: StepInspectionResult;
  selectedIds: string[];
  onToggleSelect: (elementId: string) => void;
}

type OriginalDisplayMode = "solid" | "translucent" | "hidden";

function disposeObjectTree(root: THREE.Object3D | null): void {
  if (!root) return;
  root.traverse((child) => {
    if (child instanceof THREE.Mesh) {
      child.geometry?.dispose();
      const mat = child.material;
      if (Array.isArray(mat)) {
        mat.forEach((m) => m.dispose());
      } else if (mat) {
        mat.dispose();
      }
    }
  });
}

function useLoadedGltfScene(url: string | null): { scene: THREE.Group | null; error: string | null } {
  const [scene, setScene] = useState<THREE.Group | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!url) {
      setScene((prev) => {
        disposeObjectTree(prev);
        return null;
      });
      setError(null);
      return;
    }
    let cancelled = false;
    let loadedScene: THREE.Group | null = null;
    const loader = new GLTFLoader();
    loader.load(
      url,
      (gltf) => {
        if (cancelled) {
          disposeObjectTree(gltf.scene);
          return;
        }
        loadedScene = gltf.scene;
        setScene((prev) => {
          disposeObjectTree(prev);
          return gltf.scene;
        });
        setError(null);
      },
      undefined,
      (err) => {
        if (cancelled) return;
        setScene(null);
        setError(err instanceof Error ? err.message : "GLB 加载失败");
      },
    );
    return () => {
      cancelled = true;
      disposeObjectTree(loadedScene);
    };
  }, [url]);

  return { scene, error };
}

function resolveElementId(obj: THREE.Object3D | null, elementMap: Record<string, GeometricElement>): string | null {
  let curr: THREE.Object3D | null = obj;
  while (curr) {
    if (curr.name && elementMap[curr.name]) {
      return curr.name;
    }
    // trimesh / GLTFLoader 偶尔在重名节点后追加 _1，做前缀兜底匹配
    const normalized = curr.name?.replace(/_\d+$/, "") ?? "";
    if (normalized && elementMap[normalized]) {
      return normalized;
    }
    curr = curr.parent;
  }
  return null;
}

interface OriginalModelMeshProps {
  url: string;
  inspection: StepInspectionResult;
  selectedIds: string[];
  displayMode: OriginalDisplayMode;
  clipPlane: THREE.Plane | null;
  onToggleSelect: (id: string) => void;
  onHoverChange: (el: GeometricElement | null) => void;
}

function OriginalModelMesh({
  url,
  inspection,
  selectedIds,
  displayMode,
  clipPlane,
  onToggleSelect,
  onHoverChange,
}: OriginalModelMeshProps) {
  const { scene } = useLoadedGltfScene(url);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);

  useEffect(() => {
    if (!scene) return;
    const clippingPlanes = clipPlane ? [clipPlane] : [];
    scene.traverse((child) => {
      if (!(child instanceof THREE.Mesh)) return;
      const eid = resolveElementId(child, inspection.element_map);
      const element = eid ? inspection.element_map[eid] : undefined;
      const isSelected = Boolean(eid && selectedSet.has(eid));
      const isHovered = Boolean(eid && hoveredId === eid);

      let colorHex = "#94a3b8";
      let emissiveHex = "#000000";
      let emissiveIntensity = 0;

      if (element?.kind === "hole") {
        colorHex = "#64748b";
      }
      if (isHovered) {
        colorHex = "#38bdf8";
        emissiveHex = "#0ea5e9";
        emissiveIntensity = 0.25;
      }
      if (isSelected) {
        colorHex = element?.kind === "hole" ? "#22d3ee" : "#f59e0b";
        emissiveHex = element?.kind === "hole" ? "#0891b2" : "#b45309";
        emissiveIntensity = 0.35;
      }

      const translucent = displayMode === "translucent";
      const mat = new THREE.MeshStandardMaterial({
        color: colorHex,
        emissive: emissiveHex,
        emissiveIntensity,
        metalness: 0.25,
        roughness: 0.45,
        transparent: translucent,
        opacity: translucent ? (isSelected ? 0.85 : 0.28) : 1.0,
        side: THREE.DoubleSide,
        clippingPlanes,
        clipShadows: true,
      });

      const oldMat = child.material;
      child.material = mat;
      if (Array.isArray(oldMat)) {
        oldMat.forEach((m) => m.dispose());
      } else if (oldMat) {
        oldMat.dispose();
      }
    });
  }, [scene, inspection.element_map, selectedSet, hoveredId, displayMode, clipPlane]);

  if (!scene || displayMode === "hidden") return null;

  const handlePointerMove = (e: ThreeEvent<PointerEvent>) => {
    e.stopPropagation();
    const eid = resolveElementId(e.object, inspection.element_map);
    setHoveredId(eid);
    onHoverChange(eid ? inspection.element_map[eid] : null);
  };

  const handlePointerOut = () => {
    setHoveredId(null);
    onHoverChange(null);
  };

  const handleClick = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    const eid = resolveElementId(e.object, inspection.element_map);
    if (eid) {
      onToggleSelect(eid);
    }
  };

  return (
    <primitive
      object={scene}
      onPointerMove={handlePointerMove}
      onPointerOut={handlePointerOut}
      onClick={handleClick}
    />
  );
}

interface CompanionPartMeshProps {
  url: string;
  hasInterference: boolean;
  visible: boolean;
  clipPlane: THREE.Plane | null;
}

function CompanionPartMesh({ url, hasInterference, visible, clipPlane }: CompanionPartMeshProps) {
  const { scene } = useLoadedGltfScene(url);

  useEffect(() => {
    if (!scene) return;
    const clippingPlanes = clipPlane ? [clipPlane] : [];
    const color = hasInterference ? "#ef4444" : "#10b981";
    const emissive = hasInterference ? "#7f1d1d" : "#065f46";

    scene.traverse((child) => {
      if (!(child instanceof THREE.Mesh)) return;
      const oldMat = child.material;
      child.material = new THREE.MeshStandardMaterial({
        color,
        emissive,
        emissiveIntensity: 0.16,
        metalness: 0.2,
        roughness: 0.35,
        side: THREE.DoubleSide,
        clippingPlanes,
        clipShadows: true,
      });
      if (Array.isArray(oldMat)) {
        oldMat.forEach((m) => m.dispose());
      } else if (oldMat) {
        oldMat.dispose();
      }
    });
  }, [scene, hasInterference, clipPlane]);

  if (!scene || !visible) return null;
  return <primitive object={scene} />;
}

interface CameraRigProps {
  bbox: BoundingBox;
  resetSignal: number;
}

function CameraRig({ bbox, resetSignal }: CameraRigProps) {
  const { camera } = useThree();
  const controlsRef = useRef<any>(null);

  useEffect(() => {
    const cx = bbox.center[0];
    const cy = bbox.center[1];
    const cz = bbox.center[2];
    const diag = Math.max(
      Math.hypot(bbox.size_x, bbox.size_y, bbox.size_z),
      40,
    );
    const dist = diag * 1.65;

    // 统一 CAD Z-up 坐标系
    camera.up.set(0, 0, 1);
    camera.position.set(cx + dist * 0.72, cy - dist * 0.78, cz + dist * 0.58);
    camera.near = Math.max(0.1, diag * 0.002);
    camera.far = Math.max(5000, diag * 40);
    camera.updateProjectionMatrix();

    if (controlsRef.current) {
      controlsRef.current.target.set(cx, cy, cz);
      controlsRef.current.update();
    }
  }, [bbox, resetSignal, camera]);

  return <OrbitControls ref={controlsRef} makeDefault enableDamping dampingFactor={0.08} />;
}

export const Viewport3D: React.FC<Viewport3DProps> = ({
  originalGlbUrl,
  partGlbUrl,
  partHasInterference,
  inspection,
  selectedIds,
  onToggleSelect,
}) => {
  const [originalMode, setOriginalMode] = useState<OriginalDisplayMode>("solid");
  const [showPart, setShowPart] = useState(true);
  const [clipEnabled, setClipEnabled] = useState(false);
  const [clipZ, setClipZ] = useState<number>(inspection.bbox.max_z + 10);
  const [hovered, setHovered] = useState<GeometricElement | null>(null);
  const [resetSignal, setResetSignal] = useState(0);

  useEffect(() => {
    setClipZ(inspection.bbox.max_z + 10);
    setResetSignal((v) => v + 1);
  }, [originalGlbUrl, inspection.bbox.max_z]);

  const clipPlane = useMemo(() => {
    if (!clipEnabled) return null;
    // 保留 z <= clipZ 的区域
    return new THREE.Plane(new THREE.Vector3(0, 0, -1), clipZ);
  }, [clipEnabled, clipZ]);

  const gridSize = useMemo(() => {
    const span = Math.max(inspection.bbox.size_x, inspection.bbox.size_y, 100);
    return Math.ceil((span * 3) / 50) * 50;
  }, [inspection.bbox]);

  const selectedElements = useMemo(
    () => selectedIds.map((id) => inspection.element_map[id]).filter(Boolean),
    [selectedIds, inspection.element_map],
  );

  return (
    <div className="viewport-pane">
      <div className="viewport-overlay-top">
        <div className="overlay-card">
          <span className="muted">原模型:</span>
          <button
            className={`btn btn-sm ${originalMode === "solid" ? "btn-primary" : ""}`}
            onClick={() => setOriginalMode("solid")}
          >
            实体
          </button>
          <button
            className={`btn btn-sm ${originalMode === "translucent" ? "btn-primary" : ""}`}
            onClick={() => setOriginalMode("translucent")}
          >
            半透明
          </button>
          <button
            className={`btn btn-sm ${originalMode === "hidden" ? "btn-primary" : ""}`}
            onClick={() => setOriginalMode("hidden")}
          >
            隐藏
          </button>
          {partGlbUrl && (
            <button
              className={`btn btn-sm ${showPart ? "btn-success" : ""}`}
              onClick={() => setShowPart((v) => !v)}
            >
              {showPart ? "新零件: 显示" : "新零件: 隐藏"}
            </button>
          )}
          <button className="btn btn-sm" onClick={() => setResetSignal((v) => v + 1)}>
            重置视角
          </button>
        </div>

        <div className="overlay-card">
          <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
            <input
              type="checkbox"
              checked={clipEnabled}
              onChange={(e) => setClipEnabled(e.target.checked)}
            />
            <span>Z 轴剖切</span>
          </label>
          {clipEnabled && (
            <>
              <input
                type="range"
                min={Math.floor(inspection.bbox.min_z - 20)}
                max={Math.ceil(inspection.bbox.max_z + 40)}
                step={0.5}
                value={clipZ}
                onChange={(e) => setClipZ(Number(e.target.value))}
                style={{ width: 120 }}
              />
              <span className="muted">Z ≤ {clipZ.toFixed(1)} mm</span>
            </>
          )}
        </div>
      </div>

      <Canvas
        shadows
        gl={{ antialias: true, localClippingEnabled: true }}
        camera={{ fov: 40, up: [0, 0, 1] }}
        style={{ width: "100%", height: "100%" }}
      >
        <color attach="background" args={["#0f1621"]} />
        <ambientLight intensity={0.65} />
        <directionalLight position={[150, -180, 220]} intensity={1.1} />
        <directionalLight position={[-140, 160, 120]} intensity={0.55} />
        <directionalLight position={[0, 0, -180]} intensity={0.35} />

        {/* XY 平面基准网格（CAD Z-up） */}
        <gridHelper
          args={[gridSize, 24, "#334155", "#1e293b"]}
          position={[inspection.bbox.center[0], inspection.bbox.center[1], inspection.bbox.min_z]}
          rotation={[Math.PI / 2, 0, 0]}
        />
        <axesHelper args={[Math.max(30, gridSize * 0.25)]} />

        <OriginalModelMesh
          url={originalGlbUrl}
          inspection={inspection}
          selectedIds={selectedIds}
          displayMode={originalMode}
          clipPlane={clipPlane}
          onToggleSelect={onToggleSelect}
          onHoverChange={setHovered}
        />

        {partGlbUrl && (
          <CompanionPartMesh
            url={partGlbUrl}
            hasInterference={partHasInterference}
            visible={showPart}
            clipPlane={clipPlane}
          />
        )}

        {/* 在选中元素中心显示坐标浮标 */}
        {selectedElements.map((el) => (
          <Html key={el.id} position={el.center} center distanceFactor={140} style={{ pointerEvents: "none" }}>
            <div
              style={{
                background: el.kind === "hole" ? "rgba(8,145,178,0.9)" : "rgba(217,119,6,0.9)",
                color: "#fff",
                padding: "2px 6px",
                borderRadius: 4,
                fontSize: 10,
                whiteSpace: "nowrap",
                boxShadow: "0 2px 6px rgba(0,0,0,0.4)",
              }}
            >
              {el.id}
              {el.diameter ? ` Ø${el.diameter.toFixed(1)}` : ""}
            </div>
          </Html>
        ))}

        <CameraRig bbox={inspection.bbox} resetSignal={resetSignal} />

        <GizmoHelper alignment="bottom-right" margin={[64, 64]}>
          <GizmoViewport axisColors={["#ef4444", "#22c55e", "#3b82f6"]} labelColor="#ffffff" />
        </GizmoHelper>
      </Canvas>

      <div className="viewport-overlay-bottom">
        <div className="overlay-card" style={{ maxWidth: "75%" }}>
          <span className="badge badge-info">CAD Z-up · 毫米 (mm)</span>
          <span className="muted">
            点击模型平面或安装孔进行锚定 · 包围盒 {inspection.bbox.size_x.toFixed(1)} ×{" "}
            {inspection.bbox.size_y.toFixed(1)} × {inspection.bbox.size_z.toFixed(1)} mm
          </span>
          {hovered && (
            <span className="badge badge-warn">
              悬停: {hovered.id} ({hovered.label})
            </span>
          )}
        </div>
      </div>
    </div>
  );
};
