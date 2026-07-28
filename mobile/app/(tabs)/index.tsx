import React, { useRef, useState } from 'react';
import { View, Text, StyleSheet, Platform } from 'react-native';
import {
  useCameraDevice,
  useCameraPermission,
  useFrameProcessor,
  Camera,
} from 'react-native-vision-camera';
import { useResizePlugin } from 'vision-camera-resize-plugin';
import { useKeepAwake } from 'expo-keep-awake';
import { useRunOnJS } from 'react-native-worklets-core';

import { detectLights } from '../../src/analysis/colorDetector';
import { DetectionOverlay } from '../../src/components/DetectionOverlay';
import { insertDetection } from '../../src/storage/db';
import { processDetections } from '../../src/alerts/alarm';
import { useSettings } from '../../src/hooks/useSettings';
import { useLayout } from '../../src/hooks/useLayout';
import type { Detection } from '../../src/analysis/types';

const FRAME_WIDTH = 320;
const FRAME_HEIGHT = 240;
const TAB_BAR_H = 49;

const IS_EMULATOR =
  Platform.OS === 'android' &&
  ((Platform.constants as { Model?: string }).Model?.toLowerCase().includes('sdk_gphone') ||
    (Platform.constants as { Fingerprint?: string }).Fingerprint?.toLowerCase().includes('generic') ||
    (Platform.constants as { Fingerprint?: string }).Fingerprint?.toLowerCase().includes('emulator'));

const LIGHT_COLORS: Record<string, string> = {
  red: '#ff3b30',
  green: '#30d158',
  white: '#e5e5ea',
};

function DetectionCard({ detection }: { detection: Detection }) {
  const color = LIGHT_COLORS[detection.color] ?? '#ffcc00';
  return (
    <View style={styles.detectionCard}>
      <View style={styles.detectionCardRow}>
        <View style={[styles.detectionDot, { backgroundColor: color }]} />
        <Text style={styles.detectionCardColor}>{detection.color}</Text>
      </View>
      <Text style={styles.detectionCardBearing}>{detection.bearing.toFixed(1)}°</Text>
    </View>
  );
}

export default function WatchScreen() {
  useKeepAwake();

  const { hasPermission, requestPermission } = useCameraPermission();
  const device = useCameraDevice('back');
  const { resize } = useResizePlugin();
  const { width: viewWidth, height: viewHeight, isTablet, isLandscape } = useLayout();
  const [config, , configLoaded] = useSettings();

  const [detections, setDetections] = useState<Detection[]>([]);
  const configRef = useRef(config);
  configRef.current = config;

  const handleDetections = useRunOnJS(
    async (dets: Detection[]) => {
      setDetections(dets);
      const cfg = configRef.current;
      for (const d of dets) {
        await insertDetection(d);
      }
      await processDetections(dets, cfg);
    },
    [],
  );

  const frameProcessor = useFrameProcessor(
    frame => {
      'worklet';
      const resized = resize(frame, {
        scale: { width: FRAME_WIDTH, height: FRAME_HEIGHT },
        pixelFormat: 'rgb',
        dataType: 'uint8',
      });
      const dets = detectLights(resized, FRAME_WIDTH, FRAME_HEIGHT, configRef.current);
      handleDetections(dets);
    },
    [handleDetections],
  );

  if (!hasPermission) {
    return (
      <View style={styles.center}>
        <Text style={styles.text}>Camera permission required</Text>
        <Text style={[styles.text, styles.link]} onPress={requestPermission}>
          Grant permission
        </Text>
      </View>
    );
  }

  if (!configLoaded) {
    return (
      <View style={styles.center}>
        <Text style={styles.text}>Initialising…</Text>
      </View>
    );
  }

  if (IS_EMULATOR) {
    const mockDetections: Detection[] = [
      { bearing: -12.3, color: 'red', confidence: 0.91, bbox: { x: 60, y: 80, w: 18, h: 18 } },
      { bearing: 8.7, color: 'green', confidence: 0.85, bbox: { x: 180, y: 100, w: 14, h: 14 } },
      { bearing: 24.1, color: 'white', confidence: 0.78, bbox: { x: 260, y: 60, w: 12, h: 12 } },
    ];
    const contentHeight = viewHeight - TAB_BAR_H;
    return (
      <View style={styles.container}>
        <View style={{ width: viewWidth, height: contentHeight, backgroundColor: '#0a1a0a', alignItems: 'center', justifyContent: 'center' }}>
          <Text style={{ color: '#1a3a1a', fontSize: 13 }}>[ camera preview ]</Text>
          <DetectionOverlay
            detections={mockDetections}
            frameWidth={FRAME_WIDTH}
            frameHeight={FRAME_HEIGHT}
            viewWidth={viewWidth}
            viewHeight={contentHeight}
          />
        </View>
        <View style={[styles.banner, { bottom: 60 }]}>
          {mockDetections.map((d, i) => (
            <Text key={i} style={styles.bannerText}>
              {d.color.toUpperCase()} — {d.bearing.toFixed(1)}°
            </Text>
          ))}
        </View>
      </View>
    );
  }

  if (!device) {
    return (
      <View style={styles.center}>
        <Text style={styles.text}>No camera found</Text>
      </View>
    );
  }

  const contentHeight = viewHeight - TAB_BAR_H;

  // Tablet landscape: camera left (60%) + info panel right (40%)
  if (isTablet && isLandscape) {
    const camW = Math.floor(viewWidth * 0.6);
    return (
      <View style={styles.rowContainer}>
        <View style={{ width: camW, height: contentHeight }}>
          <Camera
            style={StyleSheet.absoluteFill}
            device={device}
            isActive
            frameProcessor={frameProcessor}
            pixelFormat="yuv"
          />
          <DetectionOverlay
            detections={detections}
            frameWidth={FRAME_WIDTH}
            frameHeight={FRAME_HEIGHT}
            viewWidth={camW}
            viewHeight={contentHeight}
          />
        </View>
        <View style={styles.infoPanel}>
          <Text style={styles.infoPanelTitle}>Live Detections</Text>
          {detections.length === 0 ? (
            <Text style={styles.infoPanelEmpty}>Scanning…</Text>
          ) : (
            detections.map((d, i) => <DetectionCard key={i} detection={d} />)
          )}
        </View>
      </View>
    );
  }

  // Tablet portrait: camera top (65%) + info panel bottom (35%)
  if (isTablet && !isLandscape) {
    const camH = Math.floor(contentHeight * 0.65);
    const panelH = contentHeight - camH;
    return (
      <View style={styles.container}>
        <View style={{ width: viewWidth, height: camH }}>
          <Camera
            style={StyleSheet.absoluteFill}
            device={device}
            isActive
            frameProcessor={frameProcessor}
            pixelFormat="yuv"
          />
          <DetectionOverlay
            detections={detections}
            frameWidth={FRAME_WIDTH}
            frameHeight={FRAME_HEIGHT}
            viewWidth={viewWidth}
            viewHeight={camH}
          />
        </View>
        <View style={[styles.infoPanel, { height: panelH, flexDirection: 'row', flexWrap: 'wrap', gap: 12 }]}>
          <Text style={[styles.infoPanelTitle, { width: '100%' }]}>Live Detections</Text>
          {detections.length === 0 ? (
            <Text style={styles.infoPanelEmpty}>Scanning…</Text>
          ) : (
            detections.map((d, i) => <DetectionCard key={i} detection={d} />)
          )}
        </View>
      </View>
    );
  }

  // Phone portrait / landscape
  const bannerBottom = isLandscape ? TAB_BAR_H + 6 : 60;
  return (
    <View style={styles.container}>
      <Camera
        style={{ width: viewWidth, height: contentHeight }}
        device={device}
        isActive
        frameProcessor={frameProcessor}
        pixelFormat="yuv"
      />
      <DetectionOverlay
        detections={detections}
        frameWidth={FRAME_WIDTH}
        frameHeight={FRAME_HEIGHT}
        viewWidth={viewWidth}
        viewHeight={contentHeight}
      />
      {detections.length > 0 && (
        <View style={[styles.banner, { bottom: bannerBottom }]}>
          {detections.map((d, i) => (
            <Text key={i} style={styles.bannerText}>
              {d.color.toUpperCase()} — {d.bearing.toFixed(1)}°
            </Text>
          ))}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#000' },
  rowContainer: { flex: 1, flexDirection: 'row', backgroundColor: '#000' },
  center: { flex: 1, backgroundColor: '#000', alignItems: 'center', justifyContent: 'center', gap: 12 },
  text: { color: '#fff', fontSize: 16 },
  link: { color: '#30d158' },
  banner: {
    position: 'absolute',
    left: 0,
    right: 0,
    alignItems: 'center',
    gap: 4,
  },
  bannerText: {
    color: '#fff',
    fontSize: 14,
    fontWeight: '600',
    backgroundColor: 'rgba(0,0,0,0.7)',
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: 6,
  },
  infoPanel: {
    flex: 1,
    backgroundColor: '#0a0a0a',
    padding: 20,
    gap: 12,
  },
  infoPanelTitle: {
    color: '#555',
    fontSize: 11,
    fontWeight: '600',
    letterSpacing: 0.8,
    textTransform: 'uppercase',
  },
  infoPanelEmpty: {
    color: '#444',
    fontSize: 15,
    fontStyle: 'italic',
  },
  detectionCard: {
    backgroundColor: '#111',
    borderRadius: 10,
    padding: 14,
    gap: 6,
  },
  detectionCardRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  detectionDot: {
    width: 10,
    height: 10,
    borderRadius: 5,
  },
  detectionCardColor: {
    color: '#fff',
    fontSize: 20,
    fontWeight: '700',
    textTransform: 'capitalize',
  },
  detectionCardBearing: {
    color: '#888',
    fontSize: 15,
  },
});
