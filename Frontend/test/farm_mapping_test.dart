import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:latlong2/latlong.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:agrikey/core/map_tile_config.dart';
import 'package:agrikey/l10n/app_localizations.dart';
import 'package:agrikey/models/farm.dart';
import 'package:agrikey/screens/easy_farm.dart';
import 'package:agrikey/screens/farm_map_measurement_screen.dart';
import 'package:agrikey/services/api_service.dart';
import 'package:agrikey/services/decision_service.dart';
import 'package:agrikey/services/farm_map_draft_service.dart';
import 'package:agrikey/services/token_service.dart';
import 'package:agrikey/utils/farm_geometry.dart';
import 'package:agrikey/utils/localization.dart';

// Transparent 1x1 PNG bytes so FlutterMap TileLayer never hits the network in tests.
final Uint8List _kTransparentPng = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=',
);

class _MemoryTileProvider extends TileProvider {
  @override
  ImageProvider getImage(TileCoordinates coordinates, TileLayer options) {
    return MemoryImage(_kTransparentPng);
  }
}

class _FakeGpsGateway implements FarmGpsGateway {
  FarmLocationPermissionState permissionState;
  GpsPositionSample? currentPosition;
  final StreamController<GpsPositionSample> controller =
      StreamController<GpsPositionSample>.broadcast();
  bool openSettingsCalled = false;

  _FakeGpsGateway({
    this.permissionState = FarmLocationPermissionState.granted,
    this.currentPosition,
  });

  @override
  Future<FarmLocationPermissionState> ensurePermission() async =>
      permissionState;

  @override
  Future<GpsPositionSample?> getCurrentPosition() async => currentPosition;

  @override
  Stream<GpsPositionSample> positionStream({
    required int distanceFilterMetres,
    required int intervalSeconds,
  }) =>
      controller.stream;

  @override
  Future<bool> openAppSettings() async {
    openSettingsCalled = true;
    return true;
  }

  Future<void> dispose() => controller.close();
}

class _StubDecisionService extends DecisionService {
  int validateCalls = 0;

  @override
  Future<PlotBoundaryMeasurementDto> validatePlotBoundary({
    required List<Map<String, double>> vertices,
    String measurementMethod = 'MANUAL_MAP',
  }) async {
    validateCalls += 1;
    final pts =
        vertices.map((v) => LatLng(v['latitude']!, v['longitude']!)).toList();
    final local = FarmGeometry.validateAndMeasure(pts);
    return PlotBoundaryMeasurementDto(
      valid: true,
      areaSqM: local.areaSqM,
      areaAcres: local.areaAcres,
      areaCents: local.areaCents,
      areaHa: local.areaHa,
      perimeterM: local.perimeterM,
      centroidLat: local.centroid?.latitude ?? pts.first.latitude,
      centroidLon: local.centroid?.longitude ?? pts.first.longitude,
      vertexCount: pts.length,
      boundaryGeoJson: FarmGeometry.toGeoJsonPolygon(pts),
      calculationVersion: 'wgs84-geodesic-v1.0',
    );
  }
}

Widget _wrapScreen(
  Widget child, {
  DecisionService? decisionService,
}) {
  return ProviderScope(
    overrides: [
      if (decisionService != null)
        decisionServiceProvider.overrideWithValue(decisionService),
    ],
    child: MaterialApp(
      locale: const Locale('en'),
      supportedLocales: AppLocalizations.supportedLocales,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      home: child,
    ),
  );
}

void main() {
  setUp(() async {
    L10n.setActiveLocale('en');
    SharedPreferences.setMockInitialValues({
      'access_token': 'token-123',
      'refresh_token': 'refresh-123',
    });
    MapTileConfig.tileProviderOverride = _MemoryTileProvider();
    ApiService.clientOverride = null;
    TokenService.clientOverride = null;
  });

  tearDown(() {
    MapTileConfig.tileProviderOverride = null;
    ApiService.clientOverride = null;
    TokenService.clientOverride = null;
  });

  group('FarmGeometry & Unit Conversions', () {
    test(
        'calculates area and Indian units accurately and builds [lon, lat] GeoJSON',
        () {
      // ~100m x ~100m box around Palakkad (10.7867, 76.6547)
      // At 10.7867 N: 1 deg lat ≈ 110,612 m -> 0.00090406 deg ≈ 100 m
      // 1 deg lon ≈ 109,356 m -> 0.00091444 deg ≈ 100 m
      final square = const [
        LatLng(10.7867, 76.6547),
        LatLng(10.7867, 76.65561444),
        LatLng(10.78760406, 76.65561444),
        LatLng(10.78760406, 76.6547),
      ];

      final res = FarmGeometry.validateAndMeasure(square);
      expect(res.isValid, isTrue);
      expect(res.areaSqM, closeTo(10000.0, 120.0));
      expect(res.areaHa, closeTo(1.0, 0.02));
      expect(res.areaAcres, closeTo(2.471, 0.04));
      expect(res.areaCents, closeTo(res.areaAcres * 100.0, 0.01));
      expect(res.perimeterM, closeTo(400.0, 3.0));

      final geojson = FarmGeometry.toGeoJsonPolygon(square);
      expect(geojson['type'], 'Polygon');
      final ring = (geojson['coordinates'] as List).first as List;
      expect(ring.length, 5);
      expect(ring.first[0], closeTo(76.6547, 1e-6)); // longitude first
      expect(ring.first[1], closeTo(10.7867, 1e-6)); // latitude second
      expect(ring.first, ring.last);

      final parsedBack = FarmGeometry.fromGeoJsonPolygon(geojson);
      expect(parsedBack.length, 4);
      expect(parsedBack.first.latitude, closeTo(10.7867, 1e-6));
    });

    test(
        'rejects invalid coordinates, duplicates, and self-intersecting polygons',
        () {
      expect(
        FarmGeometry.validateAndMeasure(const [
          LatLng(10.78, 76.65),
          LatLng(10.79, 76.66),
        ]).isValid,
        isFalse,
      );

      expect(
        FarmGeometry.validateAndMeasure(const [
          LatLng(0.0, 0.0),
          LatLng(10.781, 76.650),
          LatLng(10.780, 76.651),
        ]).isValid,
        isFalse,
      );

      // Self-intersecting bowtie
      final bowtie = FarmGeometry.validateAndMeasure(const [
        LatLng(10.780, 76.650),
        LatLng(10.781, 76.651),
        LatLng(10.781, 76.650),
        LatLng(10.780, 76.651),
      ]);
      expect(bowtie.isValid, isFalse);
      expect(bowtie.errorMessage, contains('cross'));
    });

    test(
        'GPS sample evaluator rejects poor accuracy, tiny jitter, and sudden jumps',
        () {
      final t0 = DateTime.utc(2026, 12, 8, 9, 0, 0);
      const p0 = LatLng(10.7867, 76.6547);

      final poorAcc = FarmGeometry.evaluateGpsSample(
        candidate: p0,
        accuracyMetres: 42.0,
        timestamp: t0,
      );
      expect(poorAcc.accepted, isFalse);
      expect(poorAcc.poorAccuracyWarning, isTrue);

      final jitter = FarmGeometry.evaluateGpsSample(
        candidate: const LatLng(10.786705, 76.654705), // ~0.8 m
        accuracyMetres: 4.0,
        timestamp: t0.add(const Duration(seconds: 2)),
        previousAccepted: p0,
        previousTimestamp: t0,
      );
      expect(jitter.accepted, isFalse);

      final suddenJump = FarmGeometry.evaluateGpsSample(
        candidate: const LatLng(10.7950, 76.6547), // ~900 m in 2s
        accuracyMetres: 5.0,
        timestamp: t0.add(const Duration(seconds: 2)),
        previousAccepted: p0,
        previousTimestamp: t0,
      );
      expect(suddenJump.accepted, isFalse);

      final genuineWalk = FarmGeometry.evaluateGpsSample(
        candidate: const LatLng(10.78675, 76.6547), // ~5.5 m north in 4s
        accuracyMetres: 5.0,
        timestamp: t0.add(const Duration(seconds: 4)),
        previousAccepted: p0,
        previousTimestamp: t0,
      );
      expect(genuineWalk.accepted, isTrue);
    });
  });

  group('Offline Draft & API Serialization', () {
    test('saves and restores boundary drafts without storing secrets',
        () async {
      final key = FarmMapDraftService.buildDraftKey(plotName: 'Paddy East');
      await FarmMapDraftService.saveDraft(
        FarmBoundaryDraft(
          draftKey: key,
          plotName: 'Paddy East',
          soilType: 'ALLUVIAL',
          waterSource: 'Canal',
          measurementMethod: 'GPS_WALK',
          vertices: const [
            LatLng(10.7867, 76.6547),
            LatLng(10.7867, 76.6556),
            LatLng(10.7876, 76.6556),
          ],
          isPolygonClosed: true,
          pendingSync: true,
          updatedAt: DateTime.utc(2026, 12, 8, 10, 0),
        ),
      );

      final restored = await FarmMapDraftService.loadDraft(key);
      expect(restored, isNotNull);
      expect(restored!.vertices.length, 3);
      expect(restored.measurementMethod, 'GPS_WALK');
      expect(restored.pendingSync, isTrue);
      expect(jsonEncode(restored.toJson()), isNot(contains('token-123')));
    });

    test(
        'Plot JSON serialization & DecisionService plot boundary calls work cleanly',
        () async {
      final plot = Plot.fromJson({
        'id': 11,
        'plot_name': 'Chittur Plot',
        'acreage': 2.4711,
        'area_ha': 1.0,
        'area_sq_m': 10000.0,
        'area_cents': 247.11,
        'perimeter_m': 400.0,
        'soil_type': 'ALLUVIAL',
        'water_source': 'Canal',
        'latitude': 10.787,
        'longitude': 76.655,
        'measurement_method': 'MANUAL_MAP',
        'measurement_source': 'MAP_MARKED',
        'farmer_confirmed': true,
        'geo_id': 'IN-KL-PKD-GP-221643',
        'official_survey_verified': false,
        'boundary_geojson': {
          'type': 'Polygon',
          'coordinates': [
            [
              [76.6547, 10.7867],
              [76.6556, 10.7867],
              [76.6556, 10.7876],
              [76.6547, 10.7867],
            ]
          ],
        },
      });
      expect(plot.farmerConfirmed, isTrue);
      expect(plot.geoId, 'IN-KL-PKD-GP-221643');
      expect(plot.toOnboardingJson()['measurement_method'], 'MANUAL_MAP');

      ApiService.clientOverride = MockClient((req) async {
        if (req.url.path == '/api/v1/onboarding/plots/validate') {
          return http.Response(
            jsonEncode({
              'valid': true,
              'area_sq_m': 10000.0,
              'area_acres': 2.4711,
              'area_cents': 247.11,
              'area_ha': 1.0,
              'perimeter_m': 400.0,
              'centroid_lat': 10.7871,
              'centroid_lon': 76.6551,
              'vertex_count': 4,
              'boundary_geojson': plot.boundaryGeoJson,
              'calculation_version': 'wgs84-geodesic-v1.0',
            }),
            200,
          );
        }
        if (req.url.path == '/api/v1/onboarding/plots/mapped') {
          return http.Response(jsonEncode(plot.toJson()), 200);
        }
        return http.Response('{}', 404);
      });

      const svc = DecisionService();
      final measured = await svc.validatePlotBoundary(
        vertices: const [
          {'latitude': 10.7867, 'longitude': 76.6547},
          {'latitude': 10.7867, 'longitude': 76.6556},
          {'latitude': 10.7876, 'longitude': 76.6556},
          {'latitude': 10.7876, 'longitude': 76.6547},
        ],
      );
      expect(measured.areaHa, 1.0);
      expect(measured.areaCents, 247.11);

      final saved = await svc.saveMappedPlot(
        plotName: 'Chittur Plot',
        vertices: const [
          {'latitude': 10.7867, 'longitude': 76.6547},
          {'latitude': 10.7867, 'longitude': 76.6556},
          {'latitude': 10.7876, 'longitude': 76.6556},
        ],
        farmerConfirmed: true,
      );
      expect(saved.id, 11);
      expect(saved.measurementMethod, 'MANUAL_MAP');
    });
  });

  group('FarmMapMeasurementScreen Widget Behavior', () {
    testWidgets('a returning guest confirms the local boundary and gets its area without uploading it', (tester) async {
      SharedPreferences.setMockInitialValues({'guest_kerala_district':'Kollam'});
      const vertices = [
        LatLng(10.7867, 76.6547),
        LatLng(10.7867, 76.6556),
        LatLng(10.7876, 76.6556),
        LatLng(10.7876, 76.6547),
      ];
      const key = FarmMapMeasurementScreen.guestKey;
      await FarmMapDraftService.saveDraft(FarmBoundaryDraft(
        draftKey:key, plotName:'Guest',measurementMethod:'MANUAL_MAP',
        vertices:vertices,isPolygonClosed:true,pendingSync:false,updatedAt:DateTime.now()));
      final service = _StubDecisionService();
      ApiService.clientOverride=MockClient((req) async {
        if(req.url.path.endsWith('/geo/reverse')){
          return http.Response('{"state":"Kerala","district":"Palakkad"}',200);
        }
        return http.Response('{}',503);
      });
      await tester.pumpWidget(_wrapScreen(
        QuickPlot(mapFirst:true,fetchWeather:({lat,lng}) async=>null),decisionService:service));
      await tester.pumpAndSettle();
      expect(find.byType(FlutterMap), findsOneWidget);
      final use=find.byKey(const Key('finish_calculate_btn'));
      await tester.ensureVisible(use);
      await tester.tap(use);
      await tester.pumpAndSettle();
      expect(service.validateCalls,0);
      expect(find.byKey(const Key('mapped-area')),findsOneWidget);
      expect(find.textContaining(FarmGeometry.validateAndMeasure(vertices).areaAcres.toStringAsFixed(2)),findsOneWidget);
      expect(find.text('Palakkad'),findsOneWidget);
      expect(find.byKey(const Key('custom-area')),findsNothing);
      expect((await FarmMapDraftService.loadDraft(key))!.pendingSync,isFalse);
      expect(await TokenService.getAccessToken(),isNull);
    });

    testWidgets('Zoom past native tiles and mark the crosshair without changing zoom', (tester) async {
      await tester.pumpWidget(_wrapScreen(
        FarmMapMeasurementScreen(gpsGateway:_FakeGpsGateway(permissionState:FarmLocationPermissionState.denied)),
        decisionService:_StubDecisionService()));
      await tester.pumpAndSettle();
      final controller=tester.widget<FlutterMap>(find.byType(FlutterMap)).mapController!;
      final center=controller.camera.center;
      for(int i=0;i<7;i++){
        await tester.tap(find.byKey(const Key('map_zoom_in_btn')));
        await tester.pumpAndSettle();
      }
      expect(controller.camera.zoom,23);
      expect(controller.camera.center.latitude,closeTo(center.latitude,0.000001));
      await tester.tap(find.byKey(const Key('map_add_center')));
      await tester.pumpAndSettle();
      expect(find.text('1'),findsWidgets);
      expect(controller.camera.zoom,23);
      await tester.tap(find.byKey(const Key('map_zoom_out_btn')));
      await tester.pumpAndSettle();
      expect(controller.camera.zoom,22);
    });
    testWidgets(
        'manual map displays polygon controls, undo, edit, clear confirmation, and unit summary',
        (tester) async {
      final decisionSvc = _StubDecisionService();
      final gps = _FakeGpsGateway(
        currentPosition: GpsPositionSample(
          latitude: 10.7867,
          longitude: 76.6547,
          accuracyMetres: 4.5,
          timestamp: DateTime.utc(2026, 12, 8, 9, 0),
        ),
      );

      await tester.pumpWidget(
        _wrapScreen(
          FarmMapMeasurementScreen(
            plotName: 'Test Paddy Field',
            initialVertices: const [
              LatLng(10.7867, 76.6547),
              LatLng(10.7867, 76.6556),
              LatLng(10.7876, 76.6556),
              LatLng(10.7876, 76.6547),
            ],
            gpsGateway: gps,
          ),
          decisionService: decisionSvc,
        ),
      );
      await tester.pumpAndSettle();

      // Unit displays are visible (acres, cents, ha, sq m, perimeter)
      expect(find.byKey(const Key('plot_area_preview_notice')), findsOneWidget);
      expect(find.byKey(const Key('area_acres_value')), findsOneWidget);
      expect(find.byKey(const Key('area_cents_value')), findsOneWidget);
      expect(find.byKey(const Key('area_ha_value')), findsOneWidget);
      expect(find.byKey(const Key('area_sqm_value')), findsOneWidget);
      expect(find.byKey(const Key('perimeter_m_value')), findsOneWidget);

      // Calculate Area calls backend validation endpoint
      await tester.ensureVisible(find.byKey(const Key('finish_calculate_btn')));
      await tester.tap(find.byKey(const Key('finish_calculate_btn')));
      await tester.pumpAndSettle();
      expect(decisionSvc.validateCalls, 1);

      // Tap marker '1' -> select and delete corner (4 pts -> 3 pts)
      await tester.tap(find.text('1'));
      await tester.pumpAndSettle();
      expect(find.text('Corner #1 selected'), findsOneWidget);
      await tester.tap(find.text('Delete'));
      await tester.pumpAndSettle();
      expect(find.text('Local Draft • 3 pts'), findsOneWidget);

      // Add a corner or check Undo reduces 3 pts -> 2 pts
      await tester.tap(find.byKey(const Key('undo_point_btn')));
      await tester.pumpAndSettle();
      expect(find.text('Local Draft • 2 pts'), findsOneWidget);

      // Clear prompts confirmation dialog
      await tester.tap(find.byKey(const Key('clear_boundary_btn')));
      await tester.pumpAndSettle();
      expect(find.text('Clear Boundary?'), findsOneWidget);
      await tester.tap(find.text('Cancel'));
      await tester.pumpAndSettle();
      expect(find.text('Local Draft • 2 pts'), findsOneWidget);

      await gps.dispose();
    });

    testWidgets(
        'GPS walk supports start, pause, resume, poor accuracy filter, and permission denied',
        (tester) async {
      final gps = _FakeGpsGateway(
        permissionState: FarmLocationPermissionState.deniedForever,
      );

      await tester.pumpWidget(
        _wrapScreen(
          FarmMapMeasurementScreen(
            plotName: 'Chittur Walk Plot',
            initialMode: FarmMappingMode.gpsWalk,
            gpsGateway: gps,
          ),
          decisionService: _StubDecisionService(),
        ),
      );
      await tester.pumpAndSettle();

      // Permission deniedForever shows prompt + Open App Settings button when attempting Start Walk
      await tester.tap(find.byKey(const Key('gps_start_walk_btn')));
      await tester.pumpAndSettle();
      expect(find.text('Open App Settings'), findsOneWidget);

      // Grant permission & walk boundary
      gps.permissionState = FarmLocationPermissionState.granted;
      final t0 = DateTime.utc(2026, 12, 8, 9, 10, 0);
      gps.currentPosition = GpsPositionSample(
        latitude: 10.7867,
        longitude: 76.6547,
        accuracyMetres: 4.0,
        timestamp: t0,
      );

      await tester.tap(find.byKey(const Key('gps_start_walk_btn')));
      await tester.pumpAndSettle();

      // Emit poor accuracy point (rejected) followed by valid corners
      gps.controller.add(
        GpsPositionSample(
          latitude: 10.7869,
          longitude: 76.6550,
          accuracyMetres: 45.0,
          timestamp: t0.add(const Duration(seconds: 2)),
        ),
      );
      await tester.pump();
      expect(find.text('Local Draft • 1 pts'), findsOneWidget);

      gps.controller.add(
        GpsPositionSample(
          latitude: 10.7867,
          longitude: 76.6556,
          accuracyMetres: 5.0,
          timestamp: t0.add(const Duration(seconds: 12)),
        ),
      );
      await tester.pump();
      expect(find.text('Local Draft • 2 pts'), findsOneWidget);

      // Pause then Resume (farmer is still near corner 2 before walking to corner 3)
      await tester.tap(find.byKey(const Key('gps_pause_walk_btn')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('gps_resume_walk_btn')), findsOneWidget);

      gps.currentPosition = GpsPositionSample(
        latitude: 10.7867,
        longitude: 76.6556,
        accuracyMetres: 4.5,
        timestamp: t0.add(const Duration(seconds: 18)),
      );
      await tester.tap(find.byKey(const Key('gps_resume_walk_btn')));
      await tester.pumpAndSettle();

      gps.controller.add(
        GpsPositionSample(
          latitude: 10.7876,
          longitude: 76.6556,
          accuracyMetres: 4.5,
          timestamp: t0.add(const Duration(seconds: 25)),
        ),
      );
      await tester.pump();

      await tester.tap(find.byKey(const Key('gps_stop_walk_btn')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('area_acres_value')), findsOneWidget);
      expect(find.byKey(const Key('area_cents_value')), findsOneWidget);

      await gps.dispose();
    });

    testWidgets('restores unfinished offline boundary draft when screen opens',
        (tester) async {
      final key = FarmMapDraftService.buildDraftKey(plotName: 'Draft Plot');
      await FarmMapDraftService.saveDraft(
        FarmBoundaryDraft(
          draftKey: key,
          plotName: 'Draft Plot',
          measurementMethod: 'MANUAL_MAP',
          vertices: const [
            LatLng(10.7867, 76.6547),
            LatLng(10.7867, 76.6556),
            LatLng(10.7876, 76.6556),
          ],
          isPolygonClosed: true,
          pendingSync: true,
          updatedAt: DateTime.utc(2026, 12, 8, 9, 30),
        ),
      );

      final gps =
          _FakeGpsGateway(permissionState: FarmLocationPermissionState.denied);
      await tester.pumpWidget(
        _wrapScreen(
          FarmMapMeasurementScreen(
            plotName: 'Draft Plot',
            gpsGateway: gps,
          ),
          decisionService: _StubDecisionService(),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Restore'), findsOneWidget);
      await tester.tap(find.text('Restore'));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('area_acres_value')), findsOneWidget);

      await gps.dispose();
    });
  });
}
