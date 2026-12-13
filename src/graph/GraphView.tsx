import { useGraphFrame } from "./useGraphFrame";
import { useLayoutEffect, useEffect, useMemo, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent, WheelEvent as ReactWheelEvent } from "react";
import type { Hero, MatchupRelationship, SelectedRelations } from "../domain/types";
import { formatPercent } from "../domain/relationships";
import {
  findHeroInDirection,
  findNearestHeroToPoint,
  type GraphNavigationDirection
} from "./keyboardNavigation";
import {
  HERO_ATLAS_CELL_SIZE,
  HERO_ATLAS_HEIGHT,
  HERO_ATLAS_WIDTH,
  getHeroFallbackLabel,
  getHeroSpriteCell
} from "../data/heroSprite";
import { usePortraitAsset } from "../components/PortraitProvider";
import { EDGE_LABEL_HEIGHT, EDGE_LABEL_WIDTH } from "./edgeLabelLayout";
import { frameFocus, calculateOverviewCamera } from "./focusCamera";
import {
  mergeVisibleRelationships,
  selectHoverRelationships,
  selectOverviewBackbone
} from "./relationshipVisibility";
import { HEAD } from "./edgeRouting";
import { graphGeometry } from "./graphGeometry";

interface GraphViewProps {
  notices: boolean;
  heroes: Hero[];
  relationships: MatchupRelationship[];
  selectedHeroId: string | null;
  hoveredHeroId: string | null;
  matchupHeroId: string | null;
  selectedRelations: SelectedRelations;
  onSelectHero: (heroId: string) => void;
  onSelectMatchup: (heroId: string) => void;
  onHoverHero: (heroId: string | null) => void;
  onClearSelection: () => void;
}

interface DragState {
  pointerId: number;
  startX: number;
  startY: number;
  lastX: number;
  lastY: number;
  moved: boolean;
}

interface CameraState {
  anchorX: number;
  anchorY: number;
  panX: number;
  panY: number;
  zoom: number;
  focusScale: number;
}

const MIN_ZOOM = 0.55;
const MAX_ZOOM = 2.4;
const DRAG_THRESHOLD = 5;
const CAMERA_DURATION = 460;
const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));

const lerp = (from: number, to: number, progress: number) => from + (to - from) * progress;

const easeOutQuart = (progress: number) => 1 - Math.pow(1 - progress, 4);

export function GraphView({
  heroes,
  notices,
  relationships,
  selectedHeroId,
  hoveredHeroId,
  matchupHeroId,
  selectedRelations,
  onSelectHero,
  onSelectMatchup,
  onHoverHero,
  onClearSelection
}: GraphViewProps) {
  const portraitAsset = usePortraitAsset();
  const byId = useMemo(() => new Map(heroes.map((hero) => [hero.id, hero])), [heroes]);
  const selectedHero = selectedHeroId ? byId.get(selectedHeroId) : undefined;
  const relatedHeroes = useMemo(() => {
    if (!selectedHeroId) return [];

    const ids = new Set(
      [...selectedRelations.incoming, ...selectedRelations.outgoing]
        .flatMap((relationship) => [relationship.sourceHeroId, relationship.targetHeroId])
        .filter((heroId) => heroId !== selectedHeroId)
    );

    return [...ids].flatMap((heroId) => {
      const hero = byId.get(heroId);
      return hero ? [hero] : [];
    });
  }, [byId, selectedHeroId, selectedRelations]);

  const svgRef = useRef<SVGSVGElement>(null);
  const frame = useGraphFrame(svgRef, selectedHeroId + "/" + matchupHeroId, notices);
  const { width: WIDTH, height: HEIGHT } = frame;
  const isCompactViewport = WIDTH <= 640;
  const activeRelationships = useMemo(
    () => [...selectedRelations.incoming, ...selectedRelations.outgoing],
    [selectedRelations]
  );
  const framed = useMemo(() => {
    const { left, right, top, bottom } = frame;
    if (selectedHero) {
      // Keep the most complete readable frame. A badly displaced name
      // can look as if it belongs to a different hero in the same fan.
      let best:
        { score: number; geometry: ReturnType<typeof graphGeometry>; target: CameraState } | undefined;
      for (const minimum of [1, 1.12, 1.28, 1.45, 1.65, 1.9]) {
        if (best && minimum <= best.target.focusScale) continue;
        const focus = frameFocus(
          selectedHero,
          relatedHeroes,
          frame,
          matchupHeroId ? byId.get(matchupHeroId) : undefined,
          minimum
        );
        const geometry = graphGeometry(
          heroes,
          activeRelationships,
          selectedHero,
          null,
          focus.scale,
          frame,
          (x, y) => ({
            x: focus.x + (x - selectedHero.x) * focus.scale,
            y: focus.y + (y - selectedHero.y) * focus.scale
          })
        );
        const names = [...geometry.heroLabelPlacements.values()];
        const blocked =
          focus.score < 0 ||
          names.some((p) => p.crowded) ||
          [...geometry.edgeLabelPlacements.values()].some((p) => p.crowded);
        if (blocked && (best || minimum < 1.9)) continue;
        const score = focus.score - names.reduce((sum, p) => sum + Math.max(0, p.gap - 30) / 32, 0);
        if (!best || score > best.score) {
          best = {
            score,
            geometry,
            target: {
              anchorX: selectedHero.x,
              anchorY: selectedHero.y,
              panX: focus.x - WIDTH / 2,
              panY: focus.y - HEIGHT / 2,
              zoom: 1,
              focusScale: focus.scale
            }
          };
        }
        if (names.every((p) => p.gap < 42)) break;
      }
      if (best) return best;
    }
    const overview = calculateOverviewCamera(heroes, {
      width: right - left,
      height: bottom - top,
      minScale: 0.15,
      maxScale: 2,
      paddingX: Math.min(42, WIDTH * 0.04),
      paddingY: Math.min(42, HEIGHT * 0.06)
    });
    return {
      geometry: null,
      target: {
        anchorX: overview.anchorX,
        anchorY: overview.anchorY,
        panX: (left + right - WIDTH) / 2,
        panY: (top + bottom - HEIGHT) / 2,
        zoom: 1,
        focusScale: overview.scale
      }
    };
  }, [
    frame,
    heroes,
    selectedHero,
    relatedHeroes,
    matchupHeroId,
    byId,
    WIDTH,
    HEIGHT,
    activeRelationships
  ]);
  const { target } = framed;
  const [camera, setCameraState] = useState<CameraState>(target);
  const [isPanning, setIsPanning] = useState(false);
  const initialKeyboardHero = selectedHeroId
    ? byId.get(selectedHeroId)
    : findNearestHeroToPoint(heroes, WIDTH / 2, HEIGHT / 2);
  const [keyboardHeroId, setKeyboardHeroId] = useState<string | null>(initialKeyboardHero?.id ?? null);
  const cameraRef = useRef(camera);
  const animationFrameRef = useRef<number | null>(null);
  const previous = useRef({ target, selectedHeroId, matchupHeroId });
  const previousKeyboardSelectionRef = useRef(selectedHeroId);
  const dragRef = useRef<DragState | null>(null);

  const setCamera = (next: CameraState | ((current: CameraState) => CameraState)) => {
    setCameraState((current) => {
      const resolved = typeof next === "function" ? next(current) : next;
      cameraRef.current = resolved;
      return resolved;
    });
  };

  const cancelCameraAnimation = () => {
    if (animationFrameRef.current !== null) {
      window.cancelAnimationFrame(animationFrameRef.current);
      animationFrameRef.current = null;
    }
  };

  useLayoutEffect(() => {
    const last = previous.current;
    previous.current = { target, selectedHeroId, matchupHeroId };
    if (last.target === target) return;
    const moving = animationFrameRef.current !== null;
    cancelCameraAnimation();
    if (last.selectedHeroId === selectedHeroId && last.matchupHeroId === matchupHeroId && !moving) {
      setCamera(target);
      return;
    }
    const switchingHero = last.selectedHeroId && selectedHeroId && last.selectedHeroId !== selectedHeroId;
    if (switchingHero || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setCamera(target);
      return;
    }

    const from = cameraRef.current;
    const startedAt = performance.now();

    const tick = (now: number) => {
      const rawProgress = clamp((now - startedAt) / CAMERA_DURATION, 0, 1);
      const progress = easeOutQuart(rawProgress);

      setCamera({
        anchorX: lerp(from.anchorX, target.anchorX, progress),
        anchorY: lerp(from.anchorY, target.anchorY, progress),
        panX: lerp(from.panX, target.panX, progress),
        panY: lerp(from.panY, target.panY, progress),
        zoom: lerp(from.zoom, target.zoom, progress),
        focusScale: lerp(from.focusScale, target.focusScale, progress)
      });

      if (rawProgress < 1) {
        animationFrameRef.current = window.requestAnimationFrame(tick);
      } else {
        setCamera(target);
        animationFrameRef.current = null;
      }
    };

    animationFrameRef.current = window.requestAnimationFrame(tick);
  }, [target, selectedHeroId, matchupHeroId]);

  useEffect(() => cancelCameraAnimation, []);

  useEffect(() => {
    if (previousKeyboardSelectionRef.current === selectedHeroId) return;
    previousKeyboardSelectionRef.current = selectedHeroId;

    if (!selectedHeroId) return;

    setKeyboardHeroId(selectedHeroId);
    window.requestAnimationFrame(() => {
      document.getElementById(`graph-hero-${selectedHeroId}`)?.focus({ preventScroll: true });
    });
  }, [selectedHeroId]);

  const overviewRelationships = useMemo(() => selectOverviewBackbone(relationships), [relationships]);
  const hoverRelationships = useMemo(
    () =>
      hoveredHeroId && !selectedHeroId ? selectHoverRelationships(hoveredHeroId, relationships) : [],
    [hoveredHeroId, relationships, selectedHeroId]
  );
  const visibleRelationships = useMemo(
    () => mergeVisibleRelationships(overviewRelationships, activeRelationships, hoverRelationships),
    [activeRelationships, hoverRelationships, overviewRelationships]
  );
  const activeIds = new Set(
    activeRelationships.flatMap((relationship) => [relationship.sourceHeroId, relationship.targetHeroId])
  );
  const activeRelationshipIds = new Set(activeRelationships.map((relationship) => relationship.id));
  const cameraScale = camera.zoom * camera.focusScale;
  const cameraTransform = `translate(${WIDTH / 2 + camera.panX} ${HEIGHT / 2 + camera.panY}) scale(${cameraScale}) translate(${-camera.anchorX} ${-camera.anchorY})`;
  const projectGraphPoint = (x: number, y: number) => ({
    x: WIDTH / 2 + camera.panX + cameraScale * (x - camera.anchorX),
    y: HEIGHT / 2 + camera.panY + cameraScale * (y - camera.anchorY)
  });

  const hoverRelationshipIds = new Set(hoverRelationships.map((r) => r.id));
  const { projected, routes, heroLabelPlacements, edgeLabelPlacements, labelWidthFor } =
    camera === target &&
    framed.geometry &&
    (!hoveredHeroId || activeIds.has(hoveredHeroId) || selectedHeroId === hoveredHeroId)
      ? framed.geometry
      : graphGeometry(
          heroes,
          activeRelationships,
          selectedHero,
          hoveredHeroId,
          cameraScale,
          frame,
          projectGraphPoint
        );
  const screenLayer = `translate(${camera.anchorX} ${camera.anchorY}) scale(${1 / cameraScale}) translate(${-WIDTH / 2 - camera.panX} ${-HEIGHT / 2 - camera.panY})`;

  const touches = useRef(new Map<number, { x: number; y: number }>());
  const suppressClick = useRef(false);
  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    // Chromium can suppress the next tap after a fast drag. Claim only
    // moves already handled by our camera, leaving ordinary taps native.
    const claimGesture = (event: TouchEvent) => {
      if (suppressClick.current && event.cancelable) event.preventDefault();
    };
    svg.addEventListener("touchmove", claimGesture, { passive: false });
    return () => svg.removeEventListener("touchmove", claimGesture);
  }, []);

  const handlePointerDown = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (event.button !== 0) return;
    const target = event.target;
    suppressClick.current = false;
    if (event.pointerType === "touch") {
      const pointers = touches.current;
      pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      if (pointers.size >= 2) {
        suppressClick.current = true;
        cancelCameraAnimation();
        dragRef.current = null;
        for (const id of pointers.keys()) event.currentTarget.setPointerCapture(id);
        return;
      }
    }
    const onHero = target instanceof Element && target.closest(".hero-node");
    if (onHero && event.pointerType !== "touch") return;

    cancelCameraAnimation();
    dragRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      lastX: event.clientX,
      lastY: event.clientY,
      moved: false
    };
    if (!onHero) event.currentTarget.setPointerCapture(event.pointerId);
  };

  const handlePointerMove = (event: ReactPointerEvent<SVGSVGElement>) => {
    const pointers = touches.current;
    const previousPoint = pointers.get(event.pointerId);
    if (previousPoint) {
      const next = { x: event.clientX, y: event.clientY };
      pointers.set(event.pointerId, next);
      const other = [...pointers.values()].find((p) => p !== next);
      if (other) {
        const rect = event.currentTarget.getBoundingClientRect();
        const x = (previousPoint.x + other.x) / 2 - rect.left - WIDTH / 2;
        const y = (previousPoint.y + other.y) / 2 - rect.top - HEIGHT / 2;
        const factor =
          Math.hypot(next.x - other.x, next.y - other.y) /
          Math.max(1, Math.hypot(previousPoint.x - other.x, previousPoint.y - other.y));
        setCamera((current) => {
          const zoom = clamp(current.zoom * factor, MIN_ZOOM, MAX_ZOOM);
          return {
            ...current,
            zoom,
            panX: x + (next.x - previousPoint.x) / 2 - ((x - current.panX) * zoom) / current.zoom,
            panY: y + (next.y - previousPoint.y) / 2 - ((y - current.panY) * zoom) / current.zoom
          };
        });
        return;
      }
    }
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;

    const totalDistance = Math.hypot(event.clientX - drag.startX, event.clientY - drag.startY);

    if (!drag.moved && totalDistance >= DRAG_THRESHOLD) {
      drag.moved = true;
      suppressClick.current = true;
      event.currentTarget.setPointerCapture(event.pointerId);
      setIsPanning(true);
    }

    if (!drag.moved) return;

    const ctm = event.currentTarget.getScreenCTM();
    const scaleX = ctm ? Math.hypot(ctm.a, ctm.b) : 1;
    const scaleY = ctm ? Math.hypot(ctm.c, ctm.d) : 1;
    const dx = (event.clientX - drag.lastX) / Math.max(scaleX, 0.001);
    const dy = (event.clientY - drag.lastY) / Math.max(scaleY, 0.001);

    drag.lastX = event.clientX;
    drag.lastY = event.clientY;
    setCamera((current) => ({
      ...current,
      panX: current.panX + dx,
      panY: current.panY + dy
    }));
  };

  const finishPointer = (event: ReactPointerEvent<SVGSVGElement>, cancelled = false) => {
    touches.current.delete(event.pointerId);
    if (!touches.current.size) setIsPanning(false);
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;

    if (
      !cancelled &&
      !drag.moved &&
      selectedHeroId &&
      !(event.target instanceof Element && event.target.closest(".hero-node"))
    ) {
      onClearSelection();
    }

    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    dragRef.current = null;
    setIsPanning(false);
  };

  const handleWheel = (event: ReactWheelEvent<SVGSVGElement>) => {
    event.preventDefault();
    cancelCameraAnimation();

    const svg = event.currentTarget;
    const ctm = svg.getScreenCTM();
    if (!ctm) return;

    const point = svg.createSVGPoint();
    point.x = event.clientX;
    point.y = event.clientY;
    const cursor = point.matrixTransform(ctm.inverse());
    const current = cameraRef.current;
    const nextZoom = clamp(current.zoom * Math.exp(-event.deltaY * 0.0012), MIN_ZOOM, MAX_ZOOM);
    if (Math.abs(nextZoom - current.zoom) < 0.0001) return;

    const ratio = nextZoom / current.zoom;
    const centerX = WIDTH / 2;
    const centerY = HEIGHT / 2;

    setCamera({
      ...current,
      panX: cursor.x - centerX - ratio * (cursor.x - centerX - current.panX),
      panY: cursor.y - centerY - ratio * (cursor.y - centerY - current.panY),
      zoom: nextZoom
    });
  };

  return (
    <>
      <p id="graph-keyboard-instructions" className="sr-only">
        Use Tab to enter the graph. Use the arrow keys to move between nearby heroes, Enter or Space to
        select a hero, and Escape to leave the current focus or matchup.
      </p>
      <svg
        ref={svgRef}
        className={isPanning ? "graph graph-panning" : "graph"}
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        preserveAspectRatio={isCompactViewport ? "xMidYMid slice" : "xMidYMid meet"}
        role="group"
        aria-roledescription="interactive graph"
        aria-label="Dota 2 hero counter relationships"
        aria-describedby="graph-keyboard-instructions"
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={(event) => finishPointer(event)}
        onPointerCancel={(event) => finishPointer(event, true)}
        onWheel={handleWheel}
      >
        <defs>
          <marker
            id="arrow-incoming"
            viewBox="0 0 6 6"
            refX="6"
            refY="3"
            markerUnits="userSpaceOnUse"
            markerWidth={HEAD * Math.min(1, cameraScale)}
            markerHeight={HEAD * Math.min(1, cameraScale)}
            orient="auto-start-reverse"
          >
            <path d="M0 0 6 3 0 6Z" className="marker-incoming" />
          </marker>
          <marker
            id="arrow-outgoing"
            viewBox="0 0 6 6"
            refX="6"
            refY="3"
            markerUnits="userSpaceOnUse"
            markerWidth={HEAD * Math.min(1, cameraScale)}
            markerHeight={HEAD * Math.min(1, cameraScale)}
            orient="auto-start-reverse"
          >
            <path d="M0 0 6 3 0 6Z" className="marker-outgoing" />
          </marker>

          {portraitAsset.status === "ready" && (
            <>
              <image
                id="hero-atlas-image"
                href={portraitAsset.url}
                width={HERO_ATLAS_WIDTH}
                height={HERO_ATLAS_HEIGHT}
              />
              {heroes.map((hero) => {
                const sprite = getHeroSpriteCell(hero.spriteIndex);

                return (
                  <pattern
                    id={`hero-portrait-${hero.spriteIndex}`}
                    key={`hero-portrait-${hero.id}`}
                    width="1"
                    height="1"
                    viewBox={`${sprite.x} ${sprite.y} ${HERO_ATLAS_CELL_SIZE} ${HERO_ATLAS_CELL_SIZE}`}
                    preserveAspectRatio="xMidYMid slice"
                  >
                    <use href="#hero-atlas-image" />
                  </pattern>
                );
              })}
            </>
          )}
        </defs>

        <g className="graph-camera" transform={cameraTransform}>
          <g className="edges" transform={screenLayer}>
            {visibleRelationships.map((relationship) => {
              const source = byId.get(relationship.sourceHeroId);
              const target = byId.get(relationship.targetHeroId);
              if (!source || !target) return null;

              const isActive = activeRelationshipIds.has(relationship.id);
              const isHover = hoverRelationshipIds.has(relationship.id);
              const isIncoming = selectedHeroId === relationship.targetHeroId && isActive;
              const isOutgoing = selectedHeroId === relationship.sourceHeroId && isActive;
              const isMatchup = Boolean(
                matchupHeroId &&
                isActive &&
                (relationship.sourceHeroId === matchupHeroId ||
                  relationship.targetHeroId === matchupHeroId)
              );
              const edgeClass = [
                "edge",
                isActive ? "edge-active" : "",
                isIncoming ? "edge-incoming" : "",
                isOutgoing ? "edge-outgoing" : "",
                isHover && !selectedHeroId ? "edge-hover" : "",
                matchupHeroId && isActive && !isMatchup ? "edge-deemphasized" : "",
                isMatchup ? "edge-matchup" : ""
              ]
                .filter(Boolean)
                .join(" ");
              const a = projected.get(source.id)!;
              const b = projected.get(target.id)!;
              const route = isActive ? routes.get(relationship.id) : undefined;
              const markerEnd = isIncoming
                ? "url(#arrow-incoming)"
                : isOutgoing
                  ? "url(#arrow-outgoing)"
                  : undefined;

              if (route) {
                return (
                  <polyline
                    key={relationship.id}
                    className={edgeClass}
                    points={route.points.map((point) => `${point.x},${point.y}`).join(" ")}
                    fill="none"
                    markerEnd={markerEnd}
                    data-source-hero={relationship.sourceHeroId}
                    data-target-hero={relationship.targetHeroId}
                    data-route-detoured={String(route.detoured)}
                  />
                );
              }

              return (
                <line
                  key={relationship.id}
                  className={edgeClass}
                  x1={a.x}
                  y1={a.y}
                  x2={b.x}
                  y2={b.y}
                  markerEnd={markerEnd}
                  data-source-hero={relationship.sourceHeroId}
                  data-target-hero={relationship.targetHeroId}
                  data-route-detoured="false"
                />
              );
            })}
          </g>

          <g className="nodes">
            {heroes.map((hero) => {
              const isSelected = hero.id === selectedHeroId;
              const isActive = activeIds.has(hero.id) && !isSelected;
              const isHovered = hero.id === hoveredHeroId;
              const isMatchup = hero.id === matchupHeroId;
              const shouldDim = Boolean(selectedHeroId && !isSelected && !isActive);
              const node = projected.get(hero.id)!;
              const radius = node.r / cameraScale;
              const nodeClass = [
                "hero-node",
                isSelected ? "hero-selected" : "",
                isActive ? "hero-active" : "",
                isHovered ? "hero-hovered" : "",
                isMatchup ? "hero-matchup" : "",
                shouldDim ? "hero-dimmed" : ""
              ]
                .filter(Boolean)
                .join(" ");

              const activeRelationship = activeRelationships.find(
                (relationship) =>
                  relationship.sourceHeroId === hero.id || relationship.targetHeroId === hero.id
              );
              const source = activeRelationship ? byId.get(activeRelationship.sourceHeroId) : undefined;
              const target = activeRelationship ? byId.get(activeRelationship.targetHeroId) : undefined;
              const accessibleLabel = isSelected
                ? `${hero.name}, selected hero`
                : activeRelationship && source && target
                  ? `${hero.name}. ${source.name} counters ${target.name}; ${source.name} win rate ${formatPercent(activeRelationship.sourceWinRate)}`
                  : `Select ${hero.name}`;

              const activate = () => {
                if (selectedHeroId && isActive && !isSelected) onSelectMatchup(hero.id);
                else onSelectHero(hero.id);
              };

              const moveKeyboardFocus = (direction: GraphNavigationDirection) => {
                const next = findHeroInDirection(hero.id, direction, heroes);
                if (!next) return;

                setKeyboardHeroId(next.id);
                onHoverHero(next.id);

                const point = projected.get(next.id)!;
                if (
                  (isCompactViewport && !selectedHeroId) ||
                  point.x < frame.left + 30 ||
                  point.y < frame.top + 30 ||
                  point.x > frame.right - 30 ||
                  point.y > frame.bottom - 30
                ) {
                  cancelCameraAnimation();
                  setCamera((current) => ({
                    ...current,
                    anchorX: next.x,
                    anchorY: next.y,
                    panX: (frame.left + frame.right - WIDTH) / 2,
                    panY: (frame.top + frame.bottom - HEIGHT) / 2
                  }));
                }

                window.requestAnimationFrame(() => {
                  document.getElementById(`graph-hero-${next.id}`)?.focus({ preventScroll: true });
                });
              };

              return (
                <g
                  key={hero.id}
                  id={`graph-hero-${hero.id}`}
                  className={nodeClass}
                  transform={`translate(${hero.x} ${hero.y})`}
                  role="button"
                  tabIndex={hero.id === keyboardHeroId ? 0 : -1}
                  aria-label={accessibleLabel}
                  aria-pressed={isSelected}
                  onMouseEnter={() => onHoverHero(hero.id)}
                  onMouseLeave={() => onHoverHero(null)}
                  onFocus={() => {
                    setKeyboardHeroId(hero.id);
                    onHoverHero(hero.id);
                  }}
                  onBlur={() => onHoverHero(null)}
                  onClick={() => {
                    if (!suppressClick.current) activate();
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      activate();
                      return;
                    }

                    if (
                      event.key === "ArrowUp" ||
                      event.key === "ArrowDown" ||
                      event.key === "ArrowLeft" ||
                      event.key === "ArrowRight"
                    ) {
                      event.preventDefault();
                      moveKeyboardFocus(event.key);
                    }
                  }}
                >
                  <circle
                    className="node-hitarea"
                    r={Math.max(Math.min(22 / cameraScale, 32), radius + 4)}
                  />
                  <circle className="node-ring" r={node.ring / cameraScale} />
                  {portraitAsset.status === "ready" ? (
                    <circle
                      className="hero-portrait-node"
                      r={radius}
                      fill={`url(#hero-portrait-${hero.spriteIndex})`}
                    />
                  ) : (
                    <>
                      <circle
                        className={`hero-portrait-node hero-portrait-node-${portraitAsset.status}`}
                        r={radius}
                      />
                      {portraitAsset.status === "failed" && (
                        <text
                          className="hero-node-fallback-text"
                          textAnchor="middle"
                          dominantBaseline="central"
                          aria-hidden="true"
                        >
                          {getHeroFallbackLabel(hero.name)}
                        </text>
                      )}
                    </>
                  )}
                </g>
              );
            })}
          </g>

          <g className="hero-label-layer" transform={screenLayer} aria-hidden="true">
            {heroes.map((hero) => {
              const showLabel =
                hero.id === selectedHeroId || activeIds.has(hero.id) || hero.id === hoveredHeroId;

              if (!showLabel) return null;

              const placement = heroLabelPlacements.get(hero.id);
              if (!placement) return null;
              const labelWidth = placement.wrapped?.width ?? labelWidthFor(hero);
              const labelHeight = placement.wrapped?.height ?? 20;

              return (
                <g
                  key={`hero-label-${hero.id}`}
                  className="hero-label-group"
                  data-hero-label={hero.id}
                  transform={`translate(${placement.x} ${placement.y})`}
                >
                  <rect
                    className="hero-label-bg"
                    x={-labelWidth / 2}
                    y={-labelHeight / 2}
                    width={labelWidth}
                    height={labelHeight}
                    rx="3"
                  />
                  <text className="hero-label" textAnchor="middle" dominantBaseline="central">
                    {placement.wrapped ? (
                      <>
                        <tspan x="0" y="-7">
                          {placement.wrapped.lines[0]}{" "}
                        </tspan>
                        <tspan x="0" y="7">
                          {placement.wrapped.lines[1]}
                        </tspan>
                      </>
                    ) : (
                      hero.name
                    )}
                  </text>
                </g>
              );
            })}
          </g>
        </g>

        <g className="edge-label-layer" aria-hidden="true">
          {activeRelationships.map((relationship) => {
            const labelPlacement = edgeLabelPlacements.get(relationship.id);
            if (!labelPlacement) return null;

            const isIncoming = selectedHeroId === relationship.targetHeroId;
            const isOutgoing = selectedHeroId === relationship.sourceHeroId;
            const isMatchup = Boolean(
              matchupHeroId &&
              (relationship.sourceHeroId === matchupHeroId ||
                relationship.targetHeroId === matchupHeroId)
            );

            return (
              <g key={relationship.id} className="edge-label-entry">
                {labelPlacement.leader && (
                  <line
                    className={[
                      "edge-label-leader",
                      isIncoming ? "edge-incoming" : isOutgoing ? "edge-outgoing" : "",
                      matchupHeroId && !isMatchup ? "edge-deemphasized" : ""
                    ]
                      .filter(Boolean)
                      .join(" ")}
                    x1={labelPlacement.leader.x1}
                    y1={labelPlacement.leader.y1}
                    x2={labelPlacement.leader.x2}
                    y2={labelPlacement.leader.y2}
                  />
                )}
                <g
                  className={[
                    "edge-label",
                    isIncoming ? "label-incoming" : isOutgoing ? "label-outgoing" : "",
                    matchupHeroId && !isMatchup ? "edge-label-deemphasized" : ""
                  ]
                    .filter(Boolean)
                    .join(" ")}
                  transform={`translate(${labelPlacement.x} ${labelPlacement.y}) scale(${labelPlacement.scale})`}
                  data-source-hero={relationship.sourceHeroId}
                  data-target-hero={relationship.targetHeroId}
                  data-label-t={labelPlacement.t.toFixed(3)}
                  data-label-offset={labelPlacement.offset.toFixed(1)}
                  data-label-scale={labelPlacement.scale.toFixed(2)}
                  data-label-external={labelPlacement.leader ? "true" : "false"}
                >
                  <rect
                    x={-EDGE_LABEL_WIDTH / 2}
                    y={-EDGE_LABEL_HEIGHT / 2}
                    width={EDGE_LABEL_WIDTH}
                    height={EDGE_LABEL_HEIGHT}
                    rx={EDGE_LABEL_HEIGHT / 2}
                  />
                  <text textAnchor="middle" dominantBaseline="central">
                    {formatPercent(relationship.sourceWinRate)}
                  </text>
                </g>
              </g>
            );
          })}
        </g>
      </svg>
    </>
  );
}
