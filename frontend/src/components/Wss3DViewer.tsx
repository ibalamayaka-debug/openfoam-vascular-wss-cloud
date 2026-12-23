import React, { useEffect, useRef, useState } from 'react';
import '@kitware/vtk.js/Rendering/Profiles/Geometry';
import vtkFullScreenRenderWindow from '@kitware/vtk.js/Rendering/Misc/FullScreenRenderWindow';
import vtkActor from '@kitware/vtk.js/Rendering/Core/Actor';
import vtkMapper from '@kitware/vtk.js/Rendering/Core/Mapper';
import vtkXMLPolyDataReader from '@kitware/vtk.js/IO/XML/XMLPolyDataReader';
import vtkColorTransferFunction from '@kitware/vtk.js/Rendering/Core/ColorTransferFunction';
import vtkPlane from '@kitware/vtk.js/Common/DataModel/Plane';
import type { FluidFieldId, PaletteId, WallFieldId } from '../types';

interface Props {
  urls: {
    wall: string;
    slice_long: string;
    slice_cross: string;
    streamlines: string;
  } | null;
  wallField: WallFieldId;
  fluidField: FluidFieldId;
  palette: PaletteId;
  wallOpacity: number;
  showWall: boolean;
  cutaway: boolean;
  showLong: boolean;
  showCross: boolean;
  showStreams: boolean;
  showEdges: boolean;
  loadingLabel: string;
}

function applyPalette(lut: ReturnType<typeof vtkColorTransferFunction.newInstance>, lo: number, hi: number, pal: PaletteId) {
  lut.removeAllPoints();
  const span = Math.max(hi - lo, 1e-6);
  const stops: Array<[number, number, number, number]> =
    pal === 'viridis'
      ? [
          [0.0, 0.267, 0.005, 0.329],
          [0.25, 0.23, 0.322, 0.545],
          [0.5, 0.129, 0.569, 0.549],
          [0.75, 0.369, 0.788, 0.384],
          [1.0, 0.992, 0.906, 0.145],
        ]
      : pal === 'rainbow'
        ? [
            [0.0, 0.05, 0.15, 0.72],
            [0.25, 0.04, 0.65, 0.88],
            [0.5, 0.18, 0.82, 0.35],
            [0.75, 0.98, 0.74, 0.12],
            [1.0, 0.92, 0.12, 0.12],
          ]
        : [
            [0.0, 0.08, 0.18, 0.56],
            [0.25, 0.12, 0.56, 0.82],
            [0.5, 0.96, 0.76, 0.22],
            [0.78, 0.95, 0.32, 0.14],
            [1.0, 0.99, 0.95, 0.72],
          ];
  for (const [t, r, g, b] of stops) lut.addRGBPoint(lo + t * span, r, g, b);
  lut.setMappingRange(lo, hi);
  lut.updateRange();
}

function parseVtp(xmlStr: string) {
  const reader = vtkXMLPolyDataReader.newInstance();
  reader.parseAsArrayBuffer(new TextEncoder().encode(xmlStr).buffer);
  return reader.getOutputData(0);
}

export const Wss3DViewer: React.FC<Props> = ({
  urls,
  wallField,
  fluidField,
  palette,
  wallOpacity,
  showWall,
  cutaway,
  showLong,
  showCross,
  showStreams,
  showEdges,
  loadingLabel,
}) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const [loading, setLoading] = useState(false);
  const [wallRange, setWallRange] = useState<[number, number]>([0, 5]);
  const [fluidRange, setFluidRange] = useState<[number, number]>([0, 1]);

  const vtkRef = useRef<{
    renderer: ReturnType<ReturnType<typeof vtkFullScreenRenderWindow.newInstance>['getRenderer']>;
    renderWindow: ReturnType<ReturnType<typeof vtkFullScreenRenderWindow.newInstance>['getRenderWindow']>;
    fullScreen: ReturnType<typeof vtkFullScreenRenderWindow.newInstance>;
    clipPlane: ReturnType<typeof vtkPlane.newInstance>;
    wallActor: ReturnType<typeof vtkActor.newInstance>;
    wallMapper: ReturnType<typeof vtkMapper.newInstance>;
    wallLut: ReturnType<typeof vtkColorTransferFunction.newInstance>;
    longActor: ReturnType<typeof vtkActor.newInstance>;
    longMapper: ReturnType<typeof vtkMapper.newInstance>;
    crossActor: ReturnType<typeof vtkActor.newInstance>;
    crossMapper: ReturnType<typeof vtkMapper.newInstance>;
    streamActor: ReturnType<typeof vtkActor.newInstance>;
    streamMapper: ReturnType<typeof vtkMapper.newInstance>;
    fluidLut: ReturnType<typeof vtkColorTransferFunction.newInstance>;
    polys: { wall?: any; long?: any; cross?: any; stream?: any };
  } | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const fullScreen = vtkFullScreenRenderWindow.newInstance({
      rootContainer: el,
      containerStyle: { width: '100%', height: '100%', position: 'relative' },
      background: [0.05, 0.07, 0.11],
    });
    const renderer = fullScreen.getRenderer();
    const renderWindow = fullScreen.getRenderWindow();
    const clipPlane = vtkPlane.newInstance({ origin: [0, 0, 0], normal: [0, 0, -1] });

    const wallLut = vtkColorTransferFunction.newInstance();
    const fluidLut = vtkColorTransferFunction.newInstance();

    const makeLayer = (lut: any) => {
      const mapper = vtkMapper.newInstance({ interpolateScalarsBeforeMapping: true });
      mapper.setLookupTable(lut);
      mapper.setUseLookupTableScalarRange(true);
      mapper.setScalarVisibility(true);
      const actor = vtkActor.newInstance();
      actor.setMapper(mapper);
      renderer.addActor(actor);
      return { actor, mapper };
    };

    const wall = makeLayer(wallLut);
    const longL = makeLayer(fluidLut);
    const crossL = makeLayer(fluidLut);
    const streamL = makeLayer(fluidLut);

    vtkRef.current = {
      renderer,
      renderWindow,
      fullScreen,
      clipPlane,
      wallActor: wall.actor,
      wallMapper: wall.mapper,
      wallLut,
      longActor: longL.actor,
      longMapper: longL.mapper,
      crossActor: crossL.actor,
      crossMapper: crossL.mapper,
      streamActor: streamL.actor,
      streamMapper: streamL.mapper,
      fluidLut,
      polys: {},
    };

    const ro = new ResizeObserver(() => fullScreen.resize());
    ro.observe(el);
    return () => {
      ro.disconnect();
      fullScreen.delete();
      vtkRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (!urls || !vtkRef.current) return;
    let cancelled = false;
    setLoading(true);
    (async () => {
      try {
        const [wTxt, lTxt, cTxt, sTxt] = await Promise.all([
          fetch(urls.wall).then((r) => (r.ok ? r.text() : '')),
          fetch(urls.slice_long).then((r) => (r.ok ? r.text() : '')),
          fetch(urls.slice_cross).then((r) => (r.ok ? r.text() : '')),
          fetch(urls.streamlines).then((r) => (r.ok ? r.text() : '')),
        ]);
        if (cancelled || !vtkRef.current) return;
        const ctx = vtkRef.current;
        ctx.polys.wall = wTxt ? parseVtp(wTxt) : null;
        ctx.polys.long = lTxt ? parseVtp(lTxt) : null;
        ctx.polys.cross = cTxt ? parseVtp(cTxt) : null;
        ctx.polys.stream = sTxt ? parseVtp(sTxt) : null;

        if (ctx.polys.wall) ctx.wallMapper.setInputData(ctx.polys.wall);
        if (ctx.polys.long) ctx.longMapper.setInputData(ctx.polys.long);
        if (ctx.polys.cross) ctx.crossMapper.setInputData(ctx.polys.cross);
        if (ctx.polys.stream) ctx.streamMapper.setInputData(ctx.polys.stream);

        ctx.renderer.resetCamera();
        const cam = ctx.renderer.getActiveCamera();
        cam.elevation(18);
        cam.azimuth(-24);
        ctx.renderer.resetCameraClippingRange();
        ctx.renderWindow.render();
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [urls?.wall, urls?.slice_long, urls?.slice_cross, urls?.streamlines]);

  useEffect(() => {
    const ctx = vtkRef.current;
    if (!ctx) return;
    const { wall, long: longP, cross, stream } = ctx.polys;

    if (wall) {
      const arr = wall.getPointData().getArrayByName(wallField);
      if (arr) {
        wall.getPointData().setActiveScalars(wallField);
        const [lo, hi] = arr.getRange();
        const hiAdj = wallField === 'OSI' ? Math.max(hi, 0.35) : Math.max(hi, lo + 1e-3);
        applyPalette(ctx.wallLut, lo, hiAdj, palette);
        setWallRange([lo, hiAdj]);
      }
      ctx.wallMapper.removeAllClippingPlanes();
      if (cutaway) ctx.wallMapper.addClippingPlane(ctx.clipPlane);
      ctx.wallActor.setVisibility(showWall);
      ctx.wallActor.getProperty().setOpacity(wallOpacity);
      ctx.wallActor.getProperty().setEdgeVisibility(showEdges);
    }

    let fLo = Infinity;
    let fHi = -Infinity;
    for (const p of [longP, cross, stream]) {
      if (!p) continue;
      const arr = p.getPointData().getArrayByName(fluidField);
      if (arr) {
        p.getPointData().setActiveScalars(fluidField);
        const [a, b] = arr.getRange();
        if (a < fLo) fLo = a;
        if (b > fHi) fHi = b;
      }
    }
    if (Number.isFinite(fLo) && Number.isFinite(fHi)) {
      const hiAdj = Math.max(fHi, fLo + 1e-3);
      applyPalette(ctx.fluidLut, fLo, hiAdj, palette);
      setFluidRange([fLo, hiAdj]);
    }

    ctx.longActor.setVisibility(Boolean(longP && showLong));
    ctx.crossActor.setVisibility(Boolean(cross && showCross));
    ctx.streamActor.setVisibility(Boolean(stream && showStreams));
    ctx.longActor.getProperty().setEdgeVisibility(showEdges);

    ctx.renderWindow.render();
  }, [wallField, fluidField, palette, wallOpacity, showWall, cutaway, showLong, showCross, showStreams, showEdges, loading]);

  return (
    <div className="viewer-wrap">
      <div ref={containerRef} style={{ width: '100%', height: '100%' }} />
      {loading && (
        <div className="viewer-overlay">
          <div className="spinner" />
          <div>{loadingLabel}</div>
        </div>
      )}
      <div className="colorbar-stack">
        <div className="cbar-box">
          <span className="cbar-title">Wall: {wallField}</span>
          <div className={`cbar-grad pal-${palette}`} />
          <div className="cbar-ticks">
            <span>{wallRange[0].toFixed(2)}</span>
            <span>{wallRange[1].toFixed(2)}</span>
          </div>
        </div>
        <div className="cbar-box">
          <span className="cbar-title">Flow: {fluidField}</span>
          <div className={`cbar-grad pal-${palette}`} />
          <div className="cbar-ticks">
            <span>{fluidRange[0].toFixed(2)}</span>
            <span>{fluidRange[1].toFixed(2)}</span>
          </div>
        </div>
      </div>
    </div>
  );
};
