import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:geocoding/geocoding.dart' as geocoding;
import 'package:geolocator/geolocator.dart';
import 'package:latlong2/latlong.dart';

import '../core/app_state.dart';
import '../core/map_tile_config.dart';
import '../models/farm.dart';
import '../services/api_service.dart';
import '../services/decision_service.dart';
import '../services/farm_map_draft_service.dart';
import '../utils/farm_geometry.dart';
import '../utils/localization.dart';
import 'plot_auto_analysis_screen.dart';

enum FarmMappingMode {
  manualMap,
  gpsWalk,
}

enum GpsWalkPhase {
  idle,
  recording,
  paused,
  reviewing,
}

class GpsPositionSample {
  final double latitude;
  final double longitude;
  final double? accuracyMetres;
  final DateTime timestamp;

  const GpsPositionSample({
    required this.latitude,
    required this.longitude,
    this.accuracyMetres,
    required this.timestamp,
  });
}

enum FarmLocationPermissionState {
  granted,
  denied,
  deniedForever,
  serviceDisabled,
}

/// Abstracted GPS gateway enabling deterministic unit/widget testing alongside real Geolocator.
abstract class FarmGpsGateway {
  Future<FarmLocationPermissionState> ensurePermission();
  Future<GpsPositionSample?> getCurrentPosition();
  Stream<GpsPositionSample> positionStream({
    required int distanceFilterMetres,
    required int intervalSeconds,
  });
  Future<bool> openAppSettings();
}

class GeolocatorFarmGpsGateway implements FarmGpsGateway {
  const GeolocatorFarmGpsGateway();

  @override
  Future<FarmLocationPermissionState> ensurePermission() async {
    final enabled = await Geolocator.isLocationServiceEnabled();
    if (!enabled) return FarmLocationPermissionState.serviceDisabled;

    var perm = await Geolocator.checkPermission();
    if (perm == LocationPermission.denied) {
      perm = await Geolocator.requestPermission();
    }
    if (perm == LocationPermission.deniedForever) {
      return FarmLocationPermissionState.deniedForever;
    }
    if (perm == LocationPermission.denied) {
      return FarmLocationPermissionState.denied;
    }
    return FarmLocationPermissionState.granted;
  }

  @override
  Future<GpsPositionSample?> getCurrentPosition() async {
    try {
      final pos = await Geolocator.getCurrentPosition(
        timeLimit: const Duration(seconds: 6),
      );
      return GpsPositionSample(
        latitude: pos.latitude,
        longitude: pos.longitude,
        accuracyMetres: pos.accuracy,
        timestamp: pos.timestamp,
      );
    } catch (_) {
      final last = await Geolocator.getLastKnownPosition();
      if (last == null) return null;
      return GpsPositionSample(
        latitude: last.latitude,
        longitude: last.longitude,
        accuracyMetres: last.accuracy,
        timestamp: last.timestamp,
      );
    }
  }

  @override
  Stream<GpsPositionSample> positionStream({
    required int distanceFilterMetres,
    required int intervalSeconds,
  }) {
    final settings = LocationSettings(
      accuracy: LocationAccuracy.best,
      distanceFilter: distanceFilterMetres,
    );
    return Geolocator.getPositionStream(locationSettings: settings).map(
      (pos) => GpsPositionSample(
        latitude: pos.latitude,
        longitude: pos.longitude,
        accuracyMetres: pos.accuracy,
        timestamp: pos.timestamp,
      ),
    );
  }

  @override
  Future<bool> openAppSettings() => Geolocator.openAppSettings();
}

typedef FarmPlaceSearchFn = Future<LatLng?> Function(String query);

Future<LatLng?> defaultPlaceSearch(String query) async {
  try {
    final results = await geocoding.locationFromAddress(query);
    if (results.isEmpty) return null;
    return LatLng(results.first.latitude, results.first.longitude);
  } catch (_) {
    return null;
  }
}

class FarmMapMeasurementResult {
  final List<LatLng> vertices;
  final Map<String, dynamic> boundaryGeoJson;
  final double areaSqM;
  final double areaAcres;
  final double areaCents;
  final double areaHa;
  final double perimeterM;
  final double centroidLat;
  final double centroidLon;
  final String measurementMethod;
  final String measurementSource;
  final Map<String, dynamic>? gpsAccuracyMetadata;
  final bool farmerConfirmed;
  final String calculationVersion;
  final Plot? savedPlot;
  final bool savedToBackend;

  const FarmMapMeasurementResult({
    required this.vertices,
    required this.boundaryGeoJson,
    required this.areaSqM,
    required this.areaAcres,
    required this.areaCents,
    required this.areaHa,
    required this.perimeterM,
    required this.centroidLat,
    required this.centroidLon,
    required this.measurementMethod,
    required this.measurementSource,
    this.gpsAccuracyMetadata,
    required this.farmerConfirmed,
    required this.calculationVersion,
    this.savedPlot,
    this.savedToBackend = false,
  });
}

class FarmMapMeasurementScreen extends ConsumerStatefulWidget {
  final int? plotId;
  final String plotName;
  final String soilType;
  final String waterSource;
  final List<LatLng>? initialVertices;
  final LatLng? initialCenter;
  final FarmMappingMode initialMode;
  final bool saveDirectlyToBackend;
  final GpsWalkFilterConfig gpsFilterConfig;
  final FarmGpsGateway gpsGateway;
  final FarmPlaceSearchFn placeSearchFn;

  const FarmMapMeasurementScreen({
    super.key,
    this.plotId,
    this.plotName = 'Main Plot',
    this.soilType = '',
    this.waterSource = '',
    this.initialVertices,
    this.initialCenter,
    this.initialMode = FarmMappingMode.manualMap,
    this.saveDirectlyToBackend = false,
    this.gpsFilterConfig = const GpsWalkFilterConfig(),
    this.gpsGateway = const GeolocatorFarmGpsGateway(),
    this.placeSearchFn = defaultPlaceSearch,
  });

  @override
  ConsumerState<FarmMapMeasurementScreen> createState() =>
      _FarmMapMeasurementScreenState();
}

class _FarmMapMeasurementScreenState
    extends ConsumerState<FarmMapMeasurementScreen> with WidgetsBindingObserver {
  final MapController _mapController = MapController();
  final TextEditingController _searchController = TextEditingController();

  late FarmMappingMode _mode;
  FarmMapLayerType _layerType = FarmMapLayerType.satellite;
  GpsWalkPhase _walkPhase = GpsWalkPhase.idle;

  List<LatLng> _vertices = [];
  bool _isPolygonClosed = false;
  int? _selectedVertexIndex;
  bool _movingSelectedVertex = false;
  bool _farmerConfirmed = false;

  // Map viewport tracking
  LatLng _currentCenter = const LatLng(10.7867, 76.6547); // Palakkad default fallback
  double _currentZoom = 17.5;
  LatLng? _currentDeviceLatLng;
  bool _isSearching = false;
  bool _isValidatingServer = false;
  bool _isSaving = false;
  bool _savedToBackend = false;
  bool _pendingSyncRetry = false;

  // Authoritative server measurement when validated online
  PlotBoundaryMeasurementDto? _serverMeasurement;
  String? _statusBanner;
  String? _errorMessage;

  // GPS recording telemetry
  StreamSubscription<GpsPositionSample>? _gpsSub;
  final List<double> _acceptedAccuracies = [];
  double? _lastAccuracyM;
  double _distanceWalkedM = 0.0;
  int _rawGpsSamples = 0;
  DateTime? _lastAcceptedAt;
  bool _poorAccuracyWarning = false;
  bool _gpsSignalLost = false;
  String? _gpsBannerMessage;
  FarmLocationPermissionState? _permissionIssue;

  // Draft recovery
  late final String _draftKey;
  FarmBoundaryDraft? _recoverableDraft;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _mode = widget.initialMode;
    _draftKey = FarmMapDraftService.buildDraftKey(
      plotId: widget.plotId,
      plotName: widget.plotName,
    );

    if (widget.initialVertices != null && widget.initialVertices!.isNotEmpty) {
      _vertices = List<LatLng>.from(widget.initialVertices!);
      _isPolygonClosed = _vertices.length >= 3;
    }

    if (widget.initialCenter != null) {
      _currentCenter = widget.initialCenter!;
    } else if (_vertices.isNotEmpty) {
      _currentCenter = FarmGeometry.polygonCentroid(_vertices) ?? _vertices.first;
    } else if (AppState.farmLatitude != 0.0 && AppState.farmLongitude != 0.0) {
      _currentCenter = LatLng(AppState.farmLatitude, AppState.farmLongitude);
    } else if (AppState.latitude != 0.0 && AppState.longitude != 0.0) {
      _currentCenter = LatLng(AppState.latitude, AppState.longitude);
    }

    WidgetsBinding.instance.addPostFrameCallback((_) {
      _loadDraftIfAvailable();
      _centerOnCurrentLocation(quiet: true);
    });
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (_mode == FarmMappingMode.gpsWalk &&
        _walkPhase == GpsWalkPhase.recording &&
        (state == AppLifecycleState.paused ||
            state == AppLifecycleState.inactive ||
            state == AppLifecycleState.detached)) {
      _pauseGpsWalk(reason: L10n.get(
        'GPS walk paused because the app moved to the background. Tap Resume to continue.',
        'ആപ്പ് പശ്ചാത്തലത്തിലേക്ക് മാറിയതിനാൽ GPS നടത്തം താൽക്കാലികമായി നിർത്തി. തുടരാൻ പുനരാരംഭിക്കുക അമർത്തുക.',
      ));
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _cancelGpsStream();
    _searchController.dispose();
    _mapController.dispose();
    super.dispose();
  }

  void _cancelGpsStream() {
    _gpsSub?.cancel();
    _gpsSub = null;
  }

  String _methodCode() =>
      _mode == FarmMappingMode.gpsWalk ? 'GPS_WALK' : 'MANUAL_MAP';

  String _sourceCode() =>
      _mode == FarmMappingMode.gpsWalk ? 'GPS_RECORDED' : 'MAP_MARKED';

  Map<String, dynamic>? _buildGpsMetadata() {
    if (_mode != FarmMappingMode.gpsWalk && _acceptedAccuracies.isEmpty) {
      return null;
    }
    if (_acceptedAccuracies.isEmpty) {
      return {
        'recorded_point_count': _rawGpsSamples,
        'filtered_point_count': _vertices.length,
        'sampling_interval_seconds':
            widget.gpsFilterConfig.samplingIntervalSeconds.toDouble(),
        'min_distance_filter_m':
            widget.gpsFilterConfig.minDistanceBetweenPointsMetres,
      };
    }
    final minAcc = _acceptedAccuracies.reduce((a, b) => a < b ? a : b);
    final maxAcc = _acceptedAccuracies.reduce((a, b) => a > b ? a : b);
    final meanAcc =
        _acceptedAccuracies.reduce((a, b) => a + b) / _acceptedAccuracies.length;
    return {
      'mean_accuracy_m': double.parse(meanAcc.toStringAsFixed(2)),
      'max_accuracy_m': double.parse(maxAcc.toStringAsFixed(2)),
      'min_accuracy_m': double.parse(minAcc.toStringAsFixed(2)),
      'recorded_point_count': _rawGpsSamples,
      'filtered_point_count': _vertices.length,
      'sampling_interval_seconds':
          widget.gpsFilterConfig.samplingIntervalSeconds.toDouble(),
      'min_distance_filter_m':
          widget.gpsFilterConfig.minDistanceBetweenPointsMetres,
    };
  }

  Future<void> _persistDraft({bool pendingSync = false}) async {
    if (_vertices.isEmpty) {
      await FarmMapDraftService.deleteDraft(_draftKey);
      return;
    }
    await FarmMapDraftService.saveDraft(
      FarmBoundaryDraft(
        draftKey: _draftKey,
        plotId: widget.plotId,
        plotName: widget.plotName,
        soilType: widget.soilType,
        waterSource: widget.waterSource,
        measurementMethod: _methodCode(),
        vertices: _vertices,
        isPolygonClosed: _isPolygonClosed,
        pendingSync: pendingSync,
        gpsAccuracyMetadata: _buildGpsMetadata(),
        updatedAt: DateTime.now().toUtc(),
      ),
    );
  }

  Future<void> _loadDraftIfAvailable() async {
    final draft = await FarmMapDraftService.loadDraft(_draftKey);
    if (!mounted || draft == null || draft.vertices.isEmpty) return;
    setState(() {
      _recoverableDraft = draft;
      if (draft.pendingSync) _pendingSyncRetry = true;
    });
  }

  void _restoreDraft() {
    final draft = _recoverableDraft;
    if (draft == null) return;
    setState(() {
      _vertices = List<LatLng>.from(draft.vertices);
      _isPolygonClosed = draft.isPolygonClosed;
      _mode = draft.measurementMethod == 'GPS_WALK'
          ? FarmMappingMode.gpsWalk
          : FarmMappingMode.manualMap;
      _walkPhase = _mode == FarmMappingMode.gpsWalk
          ? GpsWalkPhase.reviewing
          : GpsWalkPhase.idle;
      _pendingSyncRetry = draft.pendingSync;
      _recoverableDraft = null;
      _serverMeasurement = null;
      _farmerConfirmed = false;
      _statusBanner = L10n.get(
        'Restored local draft (${_vertices.length} boundary points).',
        'ലോക്കൽ ഡ്രാഫ്റ്റ് പുനഃസ്ഥാപിച്ചു (${_vertices.length} പോയിന്റുകൾ).',
      );
      final c = FarmGeometry.polygonCentroid(_vertices);
      if (c != null) {
        _currentCenter = c;
        _moveMapSafely(c, _currentZoom);
      }
    });
  }

  Future<void> _discardRecoverableDraft() async {
    await FarmMapDraftService.deleteDraft(_draftKey);
    if (!mounted) return;
    setState(() {
      _recoverableDraft = null;
      _pendingSyncRetry = false;
    });
  }

  void _moveMapSafely(LatLng target, double zoom) {
    try {
      _mapController.move(target, zoom);
    } catch (_) {}
  }

  Future<void> _centerOnCurrentLocation({bool quiet = false}) async {
    final perm = await widget.gpsGateway.ensurePermission();
    if (!mounted) return;
    if (perm != FarmLocationPermissionState.granted) {
      setState(() {
        _permissionIssue = perm;
        if (!quiet) {
          _errorMessage = _permissionErrorText(perm);
        }
      });
      return;
    }

    final pos = await widget.gpsGateway.getCurrentPosition();
    if (!mounted) return;
    if (pos == null || !FarmGeometry.isValidCoordinate(pos.latitude, pos.longitude)) {
      setState(() {
        _gpsSignalLost = true;
        if (!quiet) {
          _errorMessage = L10n.get(
            'GPS signal is currently unavailable. Check sky view or pan the map manually.',
            'GPS സിഗ്നൽ ഇപ്പോൾ ലഭ്യമല്ല. മാപ്പ് സ്വയം നീക്കി സ്ഥലം തിരഞ്ഞെടുക്കുക.',
          );
        }
      });
      return;
    }

    final latLng = LatLng(pos.latitude, pos.longitude);
    setState(() {
      _permissionIssue = null;
      _gpsSignalLost = false;
      _currentDeviceLatLng = latLng;
      _lastAccuracyM = pos.accuracyMetres;
      if (_vertices.isEmpty && widget.initialVertices == null) {
        _currentCenter = latLng;
        _moveMapSafely(latLng, 18.0);
        _currentZoom = 18.0;
      } else if (!quiet) {
        _currentCenter = latLng;
        _moveMapSafely(latLng, _currentZoom);
      }
    });
  }

  String _permissionErrorText(FarmLocationPermissionState perm) {
    switch (perm) {
      case FarmLocationPermissionState.serviceDisabled:
        return L10n.get(
          'Location services (GPS) are turned off. Please enable GPS in device settings.',
          'ലൊക്കേഷൻ സേവനം (GPS) ഓഫ് ആണ്. ദയവായി GPS ഓൺ ചെയ്യുക.',
        );
      case FarmLocationPermissionState.deniedForever:
        return L10n.get(
          'Location permission is permanently denied. Open App Settings to allow location access.',
          'ലൊക്കേഷൻ അനുമതി സ്ഥിരമായി നിഷേധിച്ചിരിക്കുന്നു. ആപ്പ് ക്രമീകരണത്തിൽ അനുമതി നൽകുക.',
        );
      case FarmLocationPermissionState.denied:
        return L10n.get(
          'Location permission is required for GPS boundary walking.',
          'GPS അതിർത്തി നടത്തത്തിന് ലൊക്കേഷൻ അനുമതി ആവശ്യമാണ്.',
        );
      case FarmLocationPermissionState.granted:
        return '';
    }
  }

  Future<void> _searchLocation() async {
    final query = _searchController.text.trim();
    if (query.isEmpty) return;
    setState(() {
      _isSearching = true;
      _errorMessage = null;
    });
    final found = await widget.placeSearchFn(query);
    if (!mounted) return;
    setState(() => _isSearching = false);
    if (found == null) {
      setState(() {
        _errorMessage = L10n.get(
          'Location "$query" could not be found. Try village, panchayat, and district.',
          '"$query" എന്ന സ്ഥലം കണ്ടെത്താനായില്ല.',
        );
      });
      return;
    }
    setState(() {
      _currentCenter = found;
      _currentZoom = 17.5;
    });
    _moveMapSafely(found, 17.5);
  }

  void _onMapTap(LatLng point) {
    if (!FarmGeometry.isValidCoordinate(point.latitude, point.longitude)) return;

    if (_mode == FarmMappingMode.gpsWalk && _walkPhase == GpsWalkPhase.recording) {
      return;
    }

    setState(() {
      _errorMessage = null;
      _serverMeasurement = null;
      _farmerConfirmed = false;
      _savedToBackend = false;

      if (_movingSelectedVertex &&
          _selectedVertexIndex != null &&
          _selectedVertexIndex! < _vertices.length) {
        _vertices[_selectedVertexIndex!] = point;
        _movingSelectedVertex = false;
        _selectedVertexIndex = null;
      } else {
        if (_mode == FarmMappingMode.manualMap || _walkPhase == GpsWalkPhase.reviewing) {
          if (_vertices.isNotEmpty &&
              FarmGeometry.distanceMetres(_vertices.last, point) < 0.25) {
            _errorMessage = L10n.get(
              'Point is too close to the previous corner.',
              'ഈ പോയിന്റ് മുൻ മൂലയോട് വളരെ അടുത്താണ്.',
            );
            return;
          }
          _vertices.add(point);
          if (_vertices.length >= 3 && !_isPolygonClosed) {
            _isPolygonClosed = false;
          }
        }
      }
    });
    _persistDraft();
  }

  void _undoLastPoint() {
    if (_vertices.isEmpty) return;
    setState(() {
      _vertices.removeLast();
      _selectedVertexIndex = null;
      _movingSelectedVertex = false;
      _serverMeasurement = null;
      _farmerConfirmed = false;
      _savedToBackend = false;
      _errorMessage = null;
      if (_vertices.length < 3) _isPolygonClosed = false;
    });
    _persistDraft();
  }

  void _deleteSelectedVertex() {
    if (_selectedVertexIndex == null || _selectedVertexIndex! >= _vertices.length) {
      return;
    }
    setState(() {
      _vertices.removeAt(_selectedVertexIndex!);
      _selectedVertexIndex = null;
      _movingSelectedVertex = false;
      _serverMeasurement = null;
      _farmerConfirmed = false;
      _savedToBackend = false;
      _errorMessage = null;
      if (_vertices.length < 3) _isPolygonClosed = false;
    });
    _persistDraft();
  }

  Future<void> _confirmAndClearBoundary() async {
    if (_vertices.isEmpty) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(L10n.get('Clear Boundary?', 'അതിർത്തി മായ്ക്കണോ?')),
        content: Text(
          L10n.get(
            'This removes all ${_vertices.length} recorded boundary points so you can start again.',
            'രേഖപ്പെടുത്തിയ ${_vertices.length} അതിർത്തി പോയിന്റുകളും മായ്ക്കപ്പെടും.',
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: Text(L10n.get('Cancel', 'റദ്ദാക്കുക')),
          ),
          TextButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(
              L10n.get('Clear', 'മായ്ക്കുക'),
              style: const TextStyle(color: Colors.red),
            ),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    _cancelGpsStream();
    setState(() {
      _vertices = [];
      _isPolygonClosed = false;
      _selectedVertexIndex = null;
      _movingSelectedVertex = false;
      _serverMeasurement = null;
      _farmerConfirmed = false;
      _savedToBackend = false;
      _walkPhase = GpsWalkPhase.idle;
      _acceptedAccuracies.clear();
      _distanceWalkedM = 0.0;
      _rawGpsSamples = 0;
      _lastAcceptedAt = null;
      _errorMessage = null;
      _statusBanner = null;
    });
    await FarmMapDraftService.deleteDraft(_draftKey);
  }

  Future<void> _startGpsWalk() async {
    final perm = await widget.gpsGateway.ensurePermission();
    if (!mounted) return;
    if (perm != FarmLocationPermissionState.granted) {
      setState(() {
        _permissionIssue = perm;
        _errorMessage = _permissionErrorText(perm);
      });
      return;
    }

    _cancelGpsStream();
    setState(() {
      _permissionIssue = null;
      _errorMessage = null;
      _gpsSignalLost = false;
      _walkPhase = GpsWalkPhase.recording;
      _isPolygonClosed = false;
      _serverMeasurement = null;
      _farmerConfirmed = false;
      _gpsBannerMessage = L10n.get(
        'Recording active — walk around your field boundary.',
        'റെക്കോർഡിംഗ് സജീവമാണ് — കൃഷിയിടത്തിന്റെ അതിർത്തിയിലൂടെ നടക്കുക.',
      );
    });

    final initialSample = await widget.gpsGateway.getCurrentPosition();
    if (mounted && initialSample != null) {
      _handleGpsSample(initialSample);
    }

    _gpsSub = widget.gpsGateway
        .positionStream(
          distanceFilterMetres: 1,
          intervalSeconds: widget.gpsFilterConfig.samplingIntervalSeconds,
        )
        .listen(
      _handleGpsSample,
      onError: (_) {
        if (!mounted) return;
        setState(() {
          _gpsSignalLost = true;
          _gpsBannerMessage = L10n.get(
            'GPS signal temporarily lost. Wait for signal recovery or pause.',
            'GPS സിഗ്നൽ താൽക്കാലികമായി നഷ്ടപ്പെട്ടു.',
          );
        });
      },
    );
  }

  void _pauseGpsWalk({String? reason}) {
    _cancelGpsStream();
    setState(() {
      _walkPhase = GpsWalkPhase.paused;
      _gpsBannerMessage = reason ??
          L10n.get(
            'GPS walk paused. Tap Resume when ready to continue walking.',
            'GPS നടത്തം നിർത്തിവെച്ചു. തുടരാൻ പുനരാരംഭിക്കുക അമർത്തുക.',
          );
    });
    _persistDraft();
  }

  Future<void> _resumeGpsWalk() async {
    await _startGpsWalk();
  }

  void _stopGpsWalkForReview() {
    _cancelGpsStream();
    setState(() {
      _walkPhase = GpsWalkPhase.reviewing;
      if (_vertices.length >= 3) {
        _isPolygonClosed = true;
      }
      _gpsBannerMessage = L10n.get(
        'Walk stopped. Review, edit corners if needed, and confirm area.',
        'നടത്തം അവസാനിപ്പിച്ചു. പോയിന്റുകൾ പരിശോധിച്ച് വിസ്തീർണ്ണം സ്ഥിരീകരിക്കുക.',
      );
    });
    _persistDraft();
  }

  void _handleGpsSample(GpsPositionSample sample) {
    if (!mounted || _walkPhase != GpsWalkPhase.recording) return;

    final candidate = LatLng(sample.latitude, sample.longitude);
    final prev = _vertices.isNotEmpty ? _vertices.last : null;
    final decision = FarmGeometry.evaluateGpsSample(
      candidate: candidate,
      accuracyMetres: sample.accuracyMetres,
      timestamp: sample.timestamp,
      previousAccepted: prev,
      previousTimestamp: _lastAcceptedAt,
      config: widget.gpsFilterConfig,
    );

    setState(() {
      _rawGpsSamples += 1;
      _gpsSignalLost = false;
      _lastAccuracyM = sample.accuracyMetres;
      _poorAccuracyWarning = decision.poorAccuracyWarning;
      if (FarmGeometry.isValidCoordinate(sample.latitude, sample.longitude)) {
        _currentDeviceLatLng = candidate;
      }

      if (decision.accepted) {
        _vertices.add(candidate);
        _distanceWalkedM += decision.stepDistanceMetres;
        _lastAcceptedAt = sample.timestamp;
        if (sample.accuracyMetres != null && sample.accuracyMetres!.isFinite) {
          _acceptedAccuracies.add(sample.accuracyMetres!);
        }
        _currentCenter = candidate;
        _moveMapSafely(candidate, _currentZoom);
        _gpsBannerMessage = decision.poorAccuracyWarning
            ? L10n.get(
                'Point recorded with fair GPS accuracy (±${sample.accuracyMetres?.toStringAsFixed(1)} m).',
                'GPS കൃത്യത കുറവാണ് (±${sample.accuracyMetres?.toStringAsFixed(1)} m).',
              )
            : L10n.get(
                'Point #${_vertices.length} recorded (±${sample.accuracyMetres?.toStringAsFixed(1) ?? "?"} m).',
                'പോയിന്റ് #${_vertices.length} രേഖപ്പെടുത്തി.',
              );
      } else {
        _gpsBannerMessage = decision.rejectionReason;
      }
    });
    if (decision.accepted) {
      _persistDraft();
    }
  }

  Future<void> _finishAndValidateBoundary() async {
    _cancelGpsStream();
    final localCheck = FarmGeometry.validateAndMeasure(_vertices);
    if (!localCheck.isValid) {
      setState(() {
        _errorMessage = localCheck.errorMessage;
        _isPolygonClosed = false;
      });
      return;
    }

    setState(() {
      _isPolygonClosed = true;
      _isValidatingServer = true;
      _errorMessage = null;
      _statusBanner = null;
      if (_mode == FarmMappingMode.gpsWalk) {
        _walkPhase = GpsWalkPhase.reviewing;
      }
    });

    final payloadVerts = _vertices
        .map((v) => {'latitude': v.latitude, 'longitude': v.longitude})
        .toList();

    try {
      final serverRes = await ref.read(decisionServiceProvider).validatePlotBoundary(
            vertices: payloadVerts,
            measurementMethod: _methodCode(),
          );
      if (!mounted) return;
      setState(() {
        _isValidatingServer = false;
        _serverMeasurement = serverRes;
        _pendingSyncRetry = false;
        _statusBanner = L10n.get(
          'Authoritative WGS84 geodesic area calculated (${serverRes.areaAcres.toStringAsFixed(3)} acres).',
          'WGS84 ജിയോഡെസിക് വിസ്തീർണ്ണം കണക്കാക്കി (${serverRes.areaAcres.toStringAsFixed(3)} ഏക്കർ).',
        );
      });
      await _persistDraft(pendingSync: false);
    } on ApiException catch (e) {
      if (!mounted) return;
      if (e.isValidationError) {
        setState(() {
          _isValidatingServer = false;
          _serverMeasurement = null;
          _errorMessage = e.message;
        });
      } else {
        // Network/offline error -> retain local calculation & offline draft safely
        setState(() {
          _isValidatingServer = false;
          _pendingSyncRetry = true;
          _statusBanner = L10n.get(
            'Offline preview ready. Server validation failed (${e.message}); draft preserved locally.',
            'ഓഫ്‌ലൈൻ പ്രിവ്യൂ തയ്യാറാണ്. ഡ്രാഫ്റ്റ് ഫോണിൽ സുരക്ഷിതമായി സംരക്ഷിച്ചു.',
          );
        });
        await _persistDraft(pendingSync: true);
      }
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _isValidatingServer = false;
        _pendingSyncRetry = true;
        _statusBanner = L10n.get(
          'Working offline: local geodesic preview calculated and boundary saved as local draft.',
          'ഓഫ്‌ലൈൻ മോഡ്: പ്രാദേശിക വിസ്തീർണ്ണം കണക്കാക്കി ഡ്രാഫ്റ്റായി സംരക്ഷിച്ചു.',
        );
      });
      await _persistDraft(pendingSync: true);
    }
  }

  Future<void> _confirmAndSave() async {
    final localCheck = FarmGeometry.validateAndMeasure(_vertices);
    if (!localCheck.isValid) {
      setState(() => _errorMessage = localCheck.errorMessage);
      return;
    }
    if (!_farmerConfirmed) {
      setState(() {
        _errorMessage = L10n.get(
          'Please tick the confirmation box to approve this plot boundary.',
          'തുടരുന്നതിന് മുമ്പ് അതിർത്തി ശരിയാണെന്ന് സ്ഥിരീകരിക്കുക.',
        );
      });
      return;
    }

    final centroid = localCheck.centroid ?? _vertices.first;
    final gpsMeta = _buildGpsMetadata();
    final geoJson = _serverMeasurement?.boundaryGeoJson ??
        FarmGeometry.toGeoJsonPolygon(_vertices);
    final areaSqM = _serverMeasurement?.areaSqM ?? localCheck.areaSqM;
    final areaAcres = _serverMeasurement?.areaAcres ?? localCheck.areaAcres;
    final areaCents = _serverMeasurement?.areaCents ?? localCheck.areaCents;
    final areaHa = _serverMeasurement?.areaHa ?? localCheck.areaHa;
    final perimeterM = _serverMeasurement?.perimeterM ?? localCheck.perimeterM;
    final centroidLat = _serverMeasurement?.centroidLat ?? centroid.latitude;
    final centroidLon = _serverMeasurement?.centroidLon ?? centroid.longitude;
    final calcVer = _serverMeasurement?.calculationVersion ?? 'client-preview';

    Plot? persistedPlot;
    bool synced = false;

    if (widget.saveDirectlyToBackend) {
      setState(() {
        _isSaving = true;
        _errorMessage = null;
      });
      try {
        persistedPlot = await ref.read(decisionServiceProvider).saveMappedPlot(
              plotId: widget.plotId,
              plotName: widget.plotName,
              soilType: widget.soilType,
              waterSource: widget.waterSource,
              vertices: _vertices
                  .map((v) => {'latitude': v.latitude, 'longitude': v.longitude})
                  .toList(),
              measurementMethod: _methodCode(),
              measurementSource: _sourceCode(),
              gpsAccuracyMetadata: gpsMeta,
              farmerConfirmed: true,
            );
        synced = true;
        await FarmMapDraftService.deleteDraft(_draftKey);
      } on ApiException catch (e) {
        if (!mounted) return;
        setState(() => _isSaving = false);
        if (e.isValidationError) {
          setState(() => _errorMessage = e.message);
          return;
        }
        await _persistDraft(pendingSync: true);
        setState(() {
          _pendingSyncRetry = true;
          _errorMessage = L10n.get(
            'Could not sync to server (${e.message}). Saved locally as pending retry.',
            'സെർവറിലേക്ക് സംരക്ഷിക്കാൻ കഴിഞ്ഞില്ല; ഡ്രാഫ്റ്റ് ഫോണിൽ സൂക്ഷിച്ചിട്ടുണ്ട്.',
          );
        });
        return;
      } catch (e) {
        if (!mounted) return;
        await _persistDraft(pendingSync: true);
        setState(() {
          _isSaving = false;
          _pendingSyncRetry = true;
          _errorMessage = L10n.get(
            'Network error while saving boundary. Draft preserved locally.',
            'നെറ്റ്‌വർക്ക് തടസ്സം. ഡ്രാഫ്റ്റ് ഫോണിൽ സൂക്ഷിച്ചിട്ടുണ്ട്.',
          );
        });
        return;
      }
    } else {
      await _persistDraft(pendingSync: false);
    }

    if (!mounted) return;
    setState(() {
      _isSaving = false;
      _savedToBackend = synced;
    });

    if (widget.saveDirectlyToBackend) {
      if (!mounted) return;
      await Navigator.push(
        context,
        MaterialPageRoute(
          builder: (context) => PlotAutoAnalysisScreen(
            centroidLat: centroidLat,
            centroidLon: centroidLon,
            areaAcres: areaAcres,
            areaCents: areaCents,
            areaHa: areaHa,
            vertices: List<LatLng>.from(_vertices),
            measurementMethod: _methodCode(),
            measurementSource: _sourceCode(),
          ),
        ),
      );
      if (!mounted) return;
      Navigator.pop(
        context,
        FarmMapMeasurementResult(
          vertices: List<LatLng>.from(_vertices),
          boundaryGeoJson: geoJson,
          areaSqM: areaSqM,
          areaAcres: areaAcres,
          areaCents: areaCents,
          areaHa: areaHa,
          perimeterM: perimeterM,
          centroidLat: centroidLat,
          centroidLon: centroidLon,
          measurementMethod: _methodCode(),
          measurementSource: _sourceCode(),
          gpsAccuracyMetadata: gpsMeta,
          farmerConfirmed: true,
          calculationVersion: calcVer,
          savedPlot: persistedPlot,
          savedToBackend: synced,
        ),
      );
    } else {
      Navigator.pop(
        context,
        FarmMapMeasurementResult(
          vertices: List<LatLng>.from(_vertices),
          boundaryGeoJson: geoJson,
          areaSqM: areaSqM,
          areaAcres: areaAcres,
          areaCents: areaCents,
          areaHa: areaHa,
          perimeterM: perimeterM,
          centroidLat: centroidLat,
          centroidLon: centroidLon,
          measurementMethod: _methodCode(),
          measurementSource: _sourceCode(),
          gpsAccuracyMetadata: gpsMeta,
          farmerConfirmed: true,
          calculationVersion: calcVer,
          savedPlot: persistedPlot,
          savedToBackend: synced,
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final preview = FarmGeometry.validateAndMeasure(_vertices);
    final displayAcres = _serverMeasurement?.areaAcres ?? preview.areaAcres;
    final displayCents = _serverMeasurement?.areaCents ?? preview.areaCents;
    final displayHa = _serverMeasurement?.areaHa ?? preview.areaHa;
    final displaySqM = _serverMeasurement?.areaSqM ?? preview.areaSqM;
    final displayPerim = _serverMeasurement?.perimeterM ?? preview.perimeterM;
    final hasArea = _vertices.length >= 3 && (preview.isValid || _serverMeasurement != null);

    return Scaffold(
      backgroundColor: const Color(0xFFF8FBF5),
      appBar: AppBar(
        backgroundColor: Colors.green.shade800,
        foregroundColor: Colors.white,
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              L10n.get('Map & Measure Plot', 'കൃഷിയിടം മാപ്പ് ചെയ്ത് അളക്കുക'),
              style: const TextStyle(fontSize: 17, fontWeight: FontWeight.bold, color: Colors.white),
            ),
            Text(
              widget.plotName,
              style: const TextStyle(fontSize: 12, color: Colors.white70),
            ),
          ],
        ),
        actions: [
          IconButton(
            tooltip: _layerType == FarmMapLayerType.satellite
                ? 'Switch to Standard Map'
                : 'Switch to Satellite Imagery',
            icon: Icon(
              _layerType == FarmMapLayerType.satellite
                  ? Icons.map_outlined
                  : Icons.satellite_alt,
            ),
            onPressed: () {
              setState(() {
                _layerType = _layerType == FarmMapLayerType.satellite
                    ? FarmMapLayerType.standard
                    : FarmMapLayerType.satellite;
              });
            },
          ),
        ],
      ),
      body: Column(
        children: [
          // Top Mode Selector + Search Bar
          Container(
            padding: const EdgeInsets.fromLTRB(12, 10, 12, 8),
            color: Colors.white,
            child: Column(
              children: [
                Row(
                  children: [
                    Expanded(
                      child: ChoiceChip(
                        key: const Key('mode_manual_map_chip'),
                        selected: _mode == FarmMappingMode.manualMap,
                        selectedColor: Colors.green.shade100,
                        label: Text(
                          L10n.get('Manual Satellite Mark', 'മാപ്പിൽ അടയാളപ്പെടുത്തുക'),
                          overflow: TextOverflow.ellipsis,
                        ),
                        avatar: const Icon(Icons.touch_app, size: 18),
                        onSelected: (_) {
                          _cancelGpsStream();
                          setState(() {
                            _mode = FarmMappingMode.manualMap;
                            _walkPhase = GpsWalkPhase.idle;
                            _errorMessage = null;
                          });
                        },
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: ChoiceChip(
                        key: const Key('mode_gps_walk_chip'),
                        selected: _mode == FarmMappingMode.gpsWalk,
                        selectedColor: Colors.green.shade100,
                        label: Text(
                          L10n.get('GPS Boundary Walk', 'GPS നടന്ന് അളക്കുക'),
                          overflow: TextOverflow.ellipsis,
                        ),
                        avatar: const Icon(Icons.directions_walk, size: 18),
                        onSelected: (_) {
                          setState(() {
                            _mode = FarmMappingMode.gpsWalk;
                            _selectedVertexIndex = null;
                            _movingSelectedVertex = false;
                            _errorMessage = null;
                          });
                        },
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        key: const Key('farm_map_search_field'),
                        controller: _searchController,
                        textInputAction: TextInputAction.search,
                        onSubmitted: (_) => _searchLocation(),
                        decoration: InputDecoration(
                          isDense: true,
                          hintText: L10n.get(
                            'Search village, panchayat or town...',
                            'വില്ലേജ് / പഞ്ചായത്ത് തിരയുക...',
                          ),
                          prefixIcon: const Icon(Icons.search, size: 20),
                          border: OutlineInputBorder(
                            borderRadius: BorderRadius.circular(10),
                          ),
                          contentPadding: const EdgeInsets.symmetric(vertical: 8, horizontal: 10),
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    ElevatedButton(
                      onPressed: _isSearching ? null : _searchLocation,
                      style: ElevatedButton.styleFrom(
                        minimumSize: const Size(52, 40),
                        backgroundColor: Colors.green.shade700,
                        padding: const EdgeInsets.symmetric(horizontal: 12),
                      ),
                      child: _isSearching
                          ? const SizedBox(
                              width: 16,
                              height: 16,
                              child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                            )
                          : Text(L10n.get('Go', 'പോകുക')),
                    ),
                  ],
                ),
              ],
            ),
          ),

          if (_recoverableDraft != null)
            Material(
              color: Colors.amber.shade50,
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                child: Row(
                  children: [
                    Icon(Icons.restore, color: Colors.amber.shade900, size: 18),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        L10n.get(
                          'Unfinished draft found (${_recoverableDraft!.vertices.length} points).',
                          'പൂർത്തിയാക്കാത്ത ഡ്രാഫ്റ്റ് ഉണ്ട് (${_recoverableDraft!.vertices.length} പോയിന്റുകൾ).',
                        ),
                        style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
                      ),
                    ),
                    TextButton(
                      onPressed: _restoreDraft,
                      child: Text(L10n.get('Restore', 'പുനഃസ്ഥാപിക്കുക')),
                    ),
                    TextButton(
                      onPressed: _discardRecoverableDraft,
                      child: Text(L10n.get('Discard', 'കളയുക')),
                    ),
                  ],
                ),
              ),
            ),

          // Interactive Map Area
          Expanded(
            flex: 5,
            child: Stack(
              children: [
                FlutterMap(
                  key: const Key('farm_boundary_flutter_map'),
                  mapController: _mapController,
                  options: MapOptions(
                    initialCenter: _currentCenter,
                    initialZoom: _currentZoom,
                    minZoom: 3,
                    maxZoom: 20,
                    onTap: (_, latLng) => _onMapTap(latLng),
                    onPositionChanged: (cam, _) {
                      _currentCenter = cam.center;
                      _currentZoom = cam.zoom;
                    },
                  ),
                  children: [
                    TileLayer(
                      urlTemplate: MapTileConfig.urlFor(_layerType),
                      userAgentPackageName: MapTileConfig.userAgentPackageName,
                      tileProvider: MapTileConfig.tileProviderOverride,
                    ),
                    if (_vertices.length >= 3)
                      PolygonLayer(
                        polygons: [
                          Polygon(
                            points: _vertices,
                            color: FarmGeometry.hasSelfIntersection(_vertices)
                                ? Colors.red.withValues(alpha: 0.22)
                                : Colors.green.withValues(alpha: 0.26),
                            borderColor: FarmGeometry.hasSelfIntersection(_vertices)
                                ? Colors.red.shade700
                                : (_isPolygonClosed ? Colors.green.shade800 : Colors.amber.shade700),
                            borderStrokeWidth: 3.0,
                          ),
                        ],
                      ),
                    if (_vertices.length >= 2)
                      PolylineLayer(
                        polylines: [
                          Polyline(
                            points: _isPolygonClosed
                                ? [..._vertices, _vertices.first]
                                : _vertices,
                            strokeWidth: 3.0,
                            color: Colors.amber.shade600,
                          ),
                        ],
                      ),
                    MarkerLayer(
                      markers: [
                        if (_currentDeviceLatLng != null)
                          Marker(
                            point: _currentDeviceLatLng!,
                            width: 24,
                            height: 24,
                            child: Container(
                              decoration: BoxDecoration(
                                color: Colors.blue.shade600,
                                shape: BoxShape.circle,
                                border: Border.all(color: Colors.white, width: 2.5),
                              ),
                            ),
                          ),
                        for (var i = 0; i < _vertices.length; i++)
                          Marker(
                            point: _vertices[i],
                            width: 30,
                            height: 30,
                            child: GestureDetector(
                              onTap: () {
                                setState(() {
                                  _selectedVertexIndex = i;
                                  _movingSelectedVertex = false;
                                });
                              },
                              child: Container(
                                alignment: Alignment.center,
                                decoration: BoxDecoration(
                                  color: _selectedVertexIndex == i
                                      ? Colors.orange.shade800
                                      : Colors.green.shade700,
                                  shape: BoxShape.circle,
                                  border: Border.all(color: Colors.white, width: 2),
                                ),
                                child: Text(
                                  '${i + 1}',
                                  style: const TextStyle(
                                    color: Colors.white,
                                    fontSize: 11,
                                    fontWeight: FontWeight.bold,
                                  ),
                                ),
                              ),
                            ),
                          ),
                      ],
                    ),
                  ],
                ),

                // Map controls (Zoom +/- and My Location)
                Positioned(
                  right: 10,
                  top: 10,
                  child: Column(
                    children: [
                      _MapControlButton(
                        key: const Key('map_zoom_in_btn'),
                        icon: Icons.add,
                        tooltip: 'Zoom in',
                        onTap: () {
                          final z = (_currentZoom + 1).clamp(3.0, 20.0);
                          _currentZoom = z;
                          _moveMapSafely(_currentCenter, z);
                        },
                      ),
                      const SizedBox(height: 6),
                      _MapControlButton(
                        key: const Key('map_zoom_out_btn'),
                        icon: Icons.remove,
                        tooltip: 'Zoom out',
                        onTap: () {
                          final z = (_currentZoom - 1).clamp(3.0, 20.0);
                          _currentZoom = z;
                          _moveMapSafely(_currentCenter, z);
                        },
                      ),
                      const SizedBox(height: 6),
                      _MapControlButton(
                        key: const Key('map_my_location_btn'),
                        icon: Icons.my_location,
                        tooltip: 'Current location',
                        onTap: () => _centerOnCurrentLocation(quiet: false),
                      ),
                    ],
                  ),
                ),

                // Top-left status badge (Local Draft vs Saved, Layer label)
                Positioned(
                  left: 10,
                  top: 10,
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                    decoration: BoxDecoration(
                      color: Colors.black.withValues(alpha: 0.72),
                      borderRadius: BorderRadius.circular(16),
                    ),
                    child: Text(
                      _savedToBackend
                          ? L10n.get('Saved • ${_vertices.length} pts', 'സംരക്ഷിച്ചു • ${_vertices.length}')
                          : L10n.get(
                              'Local Draft • ${_vertices.length} pts',
                              'ഡ്രാഫ്റ്റ് • ${_vertices.length} പോയിന്റ്',
                            ),
                      style: const TextStyle(color: Colors.white, fontSize: 11, fontWeight: FontWeight.w600),
                    ),
                  ),
                ),

                // Selected vertex edit bar
                if (_selectedVertexIndex != null)
                  Positioned(
                    left: 10,
                    right: 60,
                    bottom: 28,
                    child: Card(
                      color: Colors.white,
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                      child: Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                        child: Row(
                          children: [
                            Expanded(
                              child: Text(
                                _movingSelectedVertex
                                    ? 'Tap new position on map for Corner #${_selectedVertexIndex! + 1}'
                                    : 'Corner #${_selectedVertexIndex! + 1} selected',
                                style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
                              ),
                            ),
                            TextButton(
                              onPressed: () => setState(() => _movingSelectedVertex = true),
                              child: Text(L10n.get('Move', 'നീക്കുക')),
                            ),
                            TextButton(
                              onPressed: _deleteSelectedVertex,
                              child: Text(
                                L10n.get('Delete', 'നീക്കം ചെയ്യുക'),
                                style: const TextStyle(color: Colors.red),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),

                // Tile attribution pill
                Positioned(
                  left: 8,
                  bottom: 6,
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                    color: Colors.white.withValues(alpha: 0.8),
                    child: Text(
                      MapTileConfig.attributionFor(_layerType),
                      style: const TextStyle(fontSize: 9, color: Colors.black87),
                    ),
                  ),
                ),
              ],
            ),
          ),

          // Lower Control + Measurement Review Panel
          Expanded(
            flex: 4,
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (_mode == FarmMappingMode.gpsWalk) _buildGpsWalkControls(),
                  if (_mode == FarmMappingMode.manualMap) _buildManualMapControls(),

                  if (_errorMessage != null) ...[
                    const SizedBox(height: 8),
                    Container(
                      padding: const EdgeInsets.all(10),
                      decoration: BoxDecoration(
                        color: Colors.red.shade50,
                        borderRadius: BorderRadius.circular(10),
                        border: Border.all(color: Colors.red.shade300),
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            _errorMessage!,
                            style: TextStyle(color: Colors.red.shade900, fontSize: 12, fontWeight: FontWeight.w600),
                          ),
                          if (_permissionIssue == FarmLocationPermissionState.deniedForever)
                            TextButton(
                              onPressed: widget.gpsGateway.openAppSettings,
                              child: Text(L10n.get('Open App Settings', 'ആപ്പ് ക്രമീകരണങ്ങൾ തുറക്കുക')),
                            ),
                        ],
                      ),
                    ),
                  ],

                  if (_statusBanner != null) ...[
                    const SizedBox(height: 8),
                    Container(
                      padding: const EdgeInsets.all(10),
                      decoration: BoxDecoration(
                        color: Colors.green.shade50,
                        borderRadius: BorderRadius.circular(10),
                        border: Border.all(color: Colors.green.shade300),
                      ),
                      child: Text(
                        _statusBanner!,
                        style: TextStyle(color: Colors.green.shade900, fontSize: 12, fontWeight: FontWeight.w600),
                      ),
                    ),
                  ],

                  if (hasArea) ...[
                    const SizedBox(height: 10),
                    _buildMeasurementSummaryCard(
                      acres: displayAcres,
                      cents: displayCents,
                      ha: displayHa,
                      sqM: displaySqM,
                      perimeterM: displayPerim,
                    ),
                    const SizedBox(height: 8),
                    CheckboxListTile(
                      key: const Key('confirm_boundary_checkbox'),
                      value: _farmerConfirmed,
                      contentPadding: EdgeInsets.zero,
                      activeColor: Colors.green.shade700,
                      title: Text(
                        L10n.get(
                          'I confirm this boundary accurately marks my farmland plot.',
                          'ഈ അതിർത്തി എന്റെ കൃഷിയിടത്തെ കൃത്യമായി കാണിക്കുന്നു എന്ന് ഞാൻ സ്ഥിരീകരിക്കുന്നു.',
                        ),
                        style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600),
                      ),
                      onChanged: (val) => setState(() => _farmerConfirmed = val ?? false),
                    ),
                    ElevatedButton.icon(
                      key: const Key('save_confirm_plot_btn'),
                      onPressed: _isSaving ? null : _confirmAndSave,
                      icon: _isSaving
                          ? const SizedBox(
                              width: 18,
                              height: 18,
                              child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                            )
                          : const Icon(Icons.check_circle_outline),
                      label: Text(
                        _pendingSyncRetry
                            ? L10n.get('Retry & Save Plot', 'വീണ്ടും ശ്രമിക്കൂ & സംരക്ഷിക്കുക')
                            : L10n.get('Save & Confirm Area', 'അളവ് സ്ഥിരീകരിച്ച് സംരക്ഷിക്കുക'),
                      ),
                      style: ElevatedButton.styleFrom(
                        backgroundColor: Colors.green.shade800,
                        minimumSize: const Size(double.infinity, 48),
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildManualMapControls() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          L10n.get(
            'Tap each corner of your farm on the satellite map. Tap a marker number to move or delete it.',
            'സാറ്റലൈറ്റ് മാപ്പിൽ കൃഷിയിടത്തിന്റെ ഓരോ മൂലയും ടാപ്പ് ചെയ്യുക.',
          ),
          style: TextStyle(fontSize: 12, color: Colors.grey.shade800),
        ),
        const SizedBox(height: 8),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            OutlinedButton.icon(
              key: const Key('undo_point_btn'),
              onPressed: _vertices.isEmpty ? null : _undoLastPoint,
              icon: const Icon(Icons.undo, size: 18),
              label: Text(L10n.get('Undo', 'തിരുത്തുക')),
            ),
            OutlinedButton.icon(
              key: const Key('clear_boundary_btn'),
              onPressed: _vertices.isEmpty ? null : _confirmAndClearBoundary,
              icon: const Icon(Icons.delete_sweep_outlined, size: 18),
              label: Text(L10n.get('Clear', 'മായ്ക്കുക')),
            ),
            ElevatedButton.icon(
              key: const Key('finish_calculate_btn'),
              onPressed: (_vertices.length < 3 || _isValidatingServer)
                  ? null
                  : _finishAndValidateBoundary,
              style: ElevatedButton.styleFrom(
                minimumSize: const Size(150, 40),
                backgroundColor: Colors.green.shade700,
              ),
              icon: _isValidatingServer
                  ? const SizedBox(
                      width: 14,
                      height: 14,
                      child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                    )
                  : const Icon(Icons.straighten, size: 18),
              label: Text(L10n.get('Calculate Area', 'വിസ്തീർണ്ണം കാണുക')),
            ),
          ],
        ),
      ],
    );
  }

  Widget _buildGpsWalkControls() {
    final accText = _lastAccuracyM != null
        ? '±${_lastAccuracyM!.toStringAsFixed(1)} m'
        : L10n.get('Waiting', 'കാത്തിരിക്കുന്നു');
    final accColor = _gpsSignalLost
        ? Colors.red.shade700
        : (_poorAccuracyWarning ? Colors.orange.shade800 : Colors.green.shade700);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Container(
          padding: const EdgeInsets.all(10),
          decoration: BoxDecoration(
            color: Colors.white,
            borderRadius: BorderRadius.circular(10),
            border: Border.all(color: Colors.green.shade200),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Text(
                    'GPS Accuracy: $accText',
                    style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.bold, color: accColor),
                  ),
                  Text(
                    'Walked: ${_distanceWalkedM.toStringAsFixed(1)} m • ${_vertices.length} pts',
                    style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
                  ),
                ],
              ),
              const SizedBox(height: 4),
              Text(
                _gpsBannerMessage ??
                    L10n.get(
                      'Stand at a plot corner and press Start Walk, then walk along the boundary.',
                      'കൃഷിയിടത്തിന്റെ ഒരു മൂലയിൽ നിന്ന് "നടത്തം തുടങ്ങുക" അമർത്തി അതിർത്തിയിലൂടെ നടക്കുക.',
                    ),
                style: TextStyle(fontSize: 11.5, color: Colors.grey.shade800),
              ),
            ],
          ),
        ),
        const SizedBox(height: 8),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            if (_walkPhase == GpsWalkPhase.idle || _walkPhase == GpsWalkPhase.reviewing)
              ElevatedButton.icon(
                key: const Key('gps_start_walk_btn'),
                onPressed: _startGpsWalk,
                style: ElevatedButton.styleFrom(
                  minimumSize: const Size(140, 40),
                  backgroundColor: Colors.green.shade700,
                ),
                icon: const Icon(Icons.play_arrow, size: 18),
                label: Text(L10n.get('Start Walk', 'നടത്തം തുടങ്ങുക')),
              ),
            if (_walkPhase == GpsWalkPhase.recording)
              OutlinedButton.icon(
                key: const Key('gps_pause_walk_btn'),
                onPressed: () => _pauseGpsWalk(),
                icon: const Icon(Icons.pause, size: 18),
                label: Text(L10n.get('Pause', 'നിർത്തുക')),
              ),
            if (_walkPhase == GpsWalkPhase.paused)
              ElevatedButton.icon(
                key: const Key('gps_resume_walk_btn'),
                onPressed: _resumeGpsWalk,
                style: ElevatedButton.styleFrom(
                  minimumSize: const Size(120, 40),
                  backgroundColor: Colors.green.shade700,
                ),
                icon: const Icon(Icons.play_arrow, size: 18),
                label: Text(L10n.get('Resume', 'തുടരുക')),
              ),
            if (_walkPhase == GpsWalkPhase.recording || _walkPhase == GpsWalkPhase.paused)
              ElevatedButton.icon(
                key: const Key('gps_stop_walk_btn'),
                onPressed: _stopGpsWalkForReview,
                style: ElevatedButton.styleFrom(
                  minimumSize: const Size(130, 40),
                  backgroundColor: Colors.orange.shade800,
                ),
                icon: const Icon(Icons.stop, size: 18),
                label: Text(L10n.get('Stop & Review', 'അവസാനിപ്പിക്കുക')),
              ),
            if (_vertices.length >= 3 && _walkPhase != GpsWalkPhase.recording)
              ElevatedButton.icon(
                key: const Key('gps_calculate_area_btn'),
                onPressed: _isValidatingServer ? null : _finishAndValidateBoundary,
                style: ElevatedButton.styleFrom(
                  minimumSize: const Size(140, 40),
                  backgroundColor: Colors.green.shade800,
                ),
                icon: const Icon(Icons.straighten, size: 18),
                label: Text(L10n.get('Calculate Area', 'വിസ്തീർണ്ണം കാണുക')),
              ),
            OutlinedButton.icon(
              onPressed: _vertices.isEmpty ? null : _undoLastPoint,
              icon: const Icon(Icons.undo, size: 18),
              label: Text(L10n.get('Undo', 'തിരുത്തുക')),
            ),
            OutlinedButton.icon(
              onPressed: _vertices.isEmpty ? null : _confirmAndClearBoundary,
              icon: const Icon(Icons.delete_sweep_outlined, size: 18),
              label: Text(L10n.get('Clear', 'മായ്ക്കുക')),
            ),
          ],
        ),
      ],
    );
  }

  Widget _buildMeasurementSummaryCard({
    required double acres,
    required double cents,
    required double ha,
    required double sqM,
    required double perimeterM,
  }) {
    final isGps = _mode == FarmMappingMode.gpsWalk;
    final meta = _buildGpsMetadata();
    final meanAcc = meta?['mean_accuracy_m'];

    return Card(
      color: Colors.white,
      elevation: 1,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(14),
        side: BorderSide(color: Colors.green.shade200),
      ),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Text(
                  L10n.get('Measured Plot Area', 'അളന്ന കൃഷിയിട വിസ്തീർണ്ണം'),
                  style: TextStyle(fontWeight: FontWeight.bold, fontSize: 14, color: Colors.green.shade900),
                ),
                Chip(
                  visualDensity: VisualDensity.compact,
                  backgroundColor: isGps ? Colors.orange.shade50 : Colors.green.shade50,
                  label: Text(
                    isGps
                        ? (meanAcc != null
                            ? 'GPS Walk (±$meanAcc m approx.)'
                            : 'GPS Walk (Approximate)')
                        : 'Manual Satellite Map',
                    style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w600),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Wrap(
              spacing: 12,
              runSpacing: 8,
              children: [
                _UnitTile(
                  key: const Key('area_acres_value'),
                  label: L10n.get('Acres (ഏക്കർ)', 'ഏക്കർ'),
                  value: acres.toStringAsFixed(3),
                  highlight: true,
                ),
                _UnitTile(
                  key: const Key('area_cents_value'),
                  label: L10n.get('Cents (സെന്റ്)', 'സെന്റ്'),
                  value: cents.toStringAsFixed(1),
                  highlight: true,
                ),
                _UnitTile(
                  key: const Key('area_ha_value'),
                  label: L10n.get('Hectares (ഹെക്ടർ)', 'ഹെക്ടർ'),
                  value: ha.toStringAsFixed(4),
                ),
                _UnitTile(
                  key: const Key('area_sqm_value'),
                  label: L10n.get('Sq. Metres (ച.മീ)', 'ച.മീ'),
                  value: sqM.toStringAsFixed(1),
                ),
                _UnitTile(
                  key: const Key('perimeter_m_value'),
                  label: L10n.get('Perimeter (ചുറ്റളവ്)', 'ചുറ്റളവ്'),
                  value: '${perimeterM.toStringAsFixed(1)} m',
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              L10n.get(
                'Note: Farmer-mapped boundaries are for farm planning only and do not constitute an official revenue survey record.',
                'കുറിപ്പ്: ഇത് കൃഷി ആസൂത്രണത്തിന് മാത്രമുള്ളതാണ്; ഔദ്യോഗിക സർവേ രേഖയല്ല.',
              ),
              style: TextStyle(fontSize: 11, color: Colors.grey.shade700),
            ),
          ],
        ),
      ),
    );
  }
}

class _MapControlButton extends StatelessWidget {
  final IconData icon;
  final String tooltip;
  final VoidCallback onTap;

  const _MapControlButton({
    super.key,
    required this.icon,
    required this.tooltip,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.white,
      elevation: 2,
      shape: const CircleBorder(),
      child: IconButton(
        tooltip: tooltip,
        icon: Icon(icon, color: Colors.green.shade800, size: 20),
        onPressed: onTap,
      ),
    );
  }
}

class _UnitTile extends StatelessWidget {
  final String label;
  final String value;
  final bool highlight;

  const _UnitTile({
    super.key,
    required this.label,
    required this.value,
    this.highlight = false,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
      decoration: BoxDecoration(
        color: highlight ? const Color(0xFFF1F8F1) : Colors.grey.shade50,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(
          color: highlight ? Colors.green.shade300 : Colors.grey.shade300,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(label, style: TextStyle(fontSize: 11, color: Colors.grey.shade700)),
          const SizedBox(height: 2),
          Text(
            value,
            style: TextStyle(
              fontSize: highlight ? 16 : 14,
              fontWeight: FontWeight.bold,
              color: highlight ? Colors.green.shade900 : Colors.black87,
            ),
          ),
        ],
      ),
    );
  }
}
