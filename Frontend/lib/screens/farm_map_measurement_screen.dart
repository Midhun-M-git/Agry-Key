import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:geolocator/geolocator.dart';
import 'package:latlong2/latlong.dart';

import '../core/app_state.dart';
import '../core/map_tile_config.dart';
import '../models/farm.dart';
import '../services/api_service.dart';
import '../services/decision_service.dart';
import '../services/farm_map_draft_service.dart';
import '../services/guest_plot.dart';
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
    final results = await ApiService.searchPlaces(query);
    if (results.isEmpty) return null;
    final place = results.first;
    return LatLng(
      (place['latitude'] as num).toDouble(),
      (place['longitude'] as num).toDouble(),
    );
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
  final String locationLabel;
  final String soilType;
  final String waterSource;
  final List<LatLng>? initialVertices;
  final LatLng? initialCenter;
  final FarmMappingMode initialMode;
  final bool saveDirectlyToBackend;
  // Guest boundaries are measured and confirmed on this phone. Only the
  // confirmed geometry can replace a previously confirmed guest plot.
  final bool guest;
  static const guestKey = GuestPlot.key;
  final GpsWalkFilterConfig gpsFilterConfig;
  final FarmGpsGateway gpsGateway;
  final FarmPlaceSearchFn placeSearchFn;

  const FarmMapMeasurementScreen({
    super.key,
    this.plotId,
    this.plotName = 'Main Plot',
    this.locationLabel = '',
    this.soilType = '',
    this.waterSource = '',
    this.initialVertices,
    this.initialCenter,
    this.initialMode = FarmMappingMode.manualMap,
    this.saveDirectlyToBackend = false,
    this.guest = false,
    this.gpsFilterConfig = const GpsWalkFilterConfig(),
    this.gpsGateway = const GeolocatorFarmGpsGateway(),
    this.placeSearchFn = defaultPlaceSearch,
  });

  @override
  ConsumerState<FarmMapMeasurementScreen> createState() =>
      _FarmMapMeasurementScreenState();
}

class _FarmMapMeasurementScreenState
    extends ConsumerState<FarmMapMeasurementScreen>
    with WidgetsBindingObserver {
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
  LatLng _currentCenter =
      const LatLng(10.7867, 76.6547); // Palakkad default fallback
  double _currentZoom = 17.5;
  LatLng? _currentDeviceLatLng;
  bool _isSearching = false;
  bool _showSearchBar = false;
  bool _isValidatingServer = false;
  bool _isSaving = false;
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
    _draftKey = widget.guest ? FarmMapMeasurementScreen.guestKey : FarmMapDraftService.buildDraftKey(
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
      _currentCenter =
          FarmGeometry.polygonCentroid(_vertices) ?? _vertices.first;
    } else if (!widget.guest && AppState.activeFarm.latitude != 0 && AppState.activeFarm.longitude != 0) {
      _currentCenter = LatLng(AppState.activeFarm.latitude, AppState.activeFarm.longitude);
    } else if (!widget.guest && AppState.latitude != 0.0 && AppState.longitude != 0.0) {
      _currentCenter = LatLng(AppState.latitude, AppState.longitude);
    }

    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!widget.guest) _loadDraftIfAvailable();
      if (widget.initialCenter == null && _vertices.isEmpty &&
          (widget.guest || AppState.activeFarm.latitude == 0)) {
        _centerOnCurrentLocation(quiet: true);
      }
    });
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (_mode == FarmMappingMode.gpsWalk &&
        _walkPhase == GpsWalkPhase.recording &&
        (state == AppLifecycleState.paused ||
            state == AppLifecycleState.inactive ||
            state == AppLifecycleState.detached)) {
      _pauseGpsWalk(
          reason: L10n.get(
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
    final meanAcc = _acceptedAccuracies.reduce((a, b) => a + b) /
        _acceptedAccuracies.length;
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

  bool _edited = false;

  Future<void> _persistDraft({bool pendingSync = false, bool confirmed = false}) async {
    if (widget.guest && !confirmed) return;
    _edited = true;
    if (mounted && (_recoverableDraft != null || (!pendingSync && _pendingSyncRetry))) {
      setState(() {
        _recoverableDraft = null;
        _pendingSyncRetry = pendingSync;
      });
    }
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
        vertices: List.of(_vertices),
        isPolygonClosed: _isPolygonClosed,
        pendingSync: pendingSync,
        gpsAccuracyMetadata: _buildGpsMetadata(),
        updatedAt: DateTime.now().toUtc(),
      ),
    );
  }

  Future<void> _loadDraftIfAvailable() async {
    final draft = await FarmMapDraftService.loadDraft(_draftKey);
    if (!mounted || draft == null || draft.vertices.isEmpty || _edited) return;
    setState(() {
      _recoverableDraft = draft;
    });
  }

  void _restoreDraft() {
    final draft = _recoverableDraft;
    if (draft == null) return;
    setState(() {
      _errorMessage = null;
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
    if (pos == null ||
        !FarmGeometry.isValidCoordinate(pos.latitude, pos.longitude)) {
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
      if (_vertices.isEmpty && widget.initialVertices == null && (!quiet || widget.initialCenter == null)) {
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
    if (!FarmGeometry.isValidCoordinate(point.latitude, point.longitude)) {
      return;
    }

    if (_mode == FarmMappingMode.gpsWalk &&
        _walkPhase == GpsWalkPhase.recording) {
      return;
    }

    setState(() {
      _errorMessage = null;
      _statusBanner = null;
      _serverMeasurement = null;
      _farmerConfirmed = false;

      if (_movingSelectedVertex &&
          _selectedVertexIndex != null &&
          _selectedVertexIndex! < _vertices.length) {
        _vertices[_selectedVertexIndex!] = point;
        _movingSelectedVertex = false;
        _selectedVertexIndex = null;
      } else {
        if (_mode == FarmMappingMode.manualMap ||
            _walkPhase == GpsWalkPhase.reviewing) {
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
      _errorMessage = null;
      if (_vertices.length < 3) _isPolygonClosed = false;
    });
    _persistDraft();
  }

  void _deleteSelectedVertex() {
    if (_selectedVertexIndex == null ||
        _selectedVertexIndex! >= _vertices.length) {
      return;
    }
    setState(() {
      _vertices.removeAt(_selectedVertexIndex!);
      _selectedVertexIndex = null;
      _movingSelectedVertex = false;
      _serverMeasurement = null;
      _farmerConfirmed = false;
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
      _pendingSyncRetry = false;
      _recoverableDraft = null;
      _isPolygonClosed = false;
      _selectedVertexIndex = null;
      _movingSelectedVertex = false;
      _serverMeasurement = null;
      _farmerConfirmed = false;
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

  Future<void> _openLocationSettings() async {
    try {
      final opened = await widget.gpsGateway.openAppSettings();
      if (!opened && mounted) {
        setState(() => _errorMessage =
            'Could not open device settings. Enable location permission in Settings.');
      }
    } catch (_) {
      if (mounted) {
        setState(() => _errorMessage =
            'Could not open device settings. Enable location permission in Settings.');
      }
    }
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
      final serverRes =
          await ref.read(decisionServiceProvider).validatePlotBoundary(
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

  Future<void> _confirmAndSave({bool localOnly = false}) async {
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
    Plot? persistedPlot;
    bool synced = false;

    if (widget.saveDirectlyToBackend && !localOnly) {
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
                  .map(
                      (v) => {'latitude': v.latitude, 'longitude': v.longitude})
                  .toList(),
              measurementMethod: _methodCode(),
              measurementSource: _sourceCode(),
              gpsAccuracyMetadata: gpsMeta,
              farmerConfirmed: true,
            );
        synced = true;
      } catch (error) {
        if (!mounted) return;
        final rejected = error is ApiException &&
            (error.statusCode ?? 0) >= 400 && (error.statusCode ?? 0) < 500;
        setState(() {
          _isSaving = false;
          _pendingSyncRetry = !rejected;
          _errorMessage = rejected ? error.message : null;
        });
        return;
      }
      try {
        await FarmMapDraftService.deleteDraft(_draftKey);
      } catch (_) {
        debugPrint('Could not clear saved map draft');
      }
    } else if (!localOnly) {
      await _persistDraft(pendingSync: false);
    }

    if (!mounted) return;
    setState(() {
      _isSaving = false;
      _pendingSyncRetry = false;
    });

    final geoJson = persistedPlot?.boundaryGeoJson ?? _serverMeasurement?.boundaryGeoJson ??
        FarmGeometry.toGeoJsonPolygon(_vertices);
    final areaSqM = persistedPlot?.areaSqM ?? _serverMeasurement?.areaSqM ?? localCheck.areaSqM;
    final areaAcres = persistedPlot?.acreage ?? _serverMeasurement?.areaAcres ?? localCheck.areaAcres;
    final areaCents = persistedPlot?.areaCents ?? _serverMeasurement?.areaCents ?? localCheck.areaCents;
    final areaHa = persistedPlot?.areaHa ?? _serverMeasurement?.areaHa ?? localCheck.areaHa;
    final perimeterM = persistedPlot?.perimeterM ?? _serverMeasurement?.perimeterM ?? localCheck.perimeterM;
    final centroidLat = persistedPlot?.latitude ?? _serverMeasurement?.centroidLat ?? centroid.latitude;
    final centroidLon = persistedPlot?.longitude ?? _serverMeasurement?.centroidLon ?? centroid.longitude;
    final calcVer = persistedPlot?.calculationVersion ?? _serverMeasurement?.calculationVersion ?? 'client-preview';

    if (widget.saveDirectlyToBackend && !localOnly) {
      final analysisConfirmed = await Navigator.push<bool>(
        context,
        MaterialPageRoute(
          builder: (context) => PlotAutoAnalysisScreen(
            plotId: persistedPlot?.id,
            initialCropSowed: persistedPlot?.cropSowed,
            initialCurrentCrop: persistedPlot?.currentCrop,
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
      // This map is also opened with Navigator.push during onboarding. Return
      // the saved plot result to that caller; it owns the route transition.
      if (analysisConfirmed != true) return;
      final result = FarmMapMeasurementResult(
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
      );
      if (Navigator.canPop(context)) {
        Navigator.pop(context, result);
      } else {
        setState(
            () => _statusBanner = 'Plot saved. You can go back when ready.');
      }
    } else {
      final result = FarmMapMeasurementResult(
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
      );
      if (Navigator.canPop(context)) {
        Navigator.pop(context, result);
      } else {
        setState(() => _statusBanner =
            'Boundary saved locally. You can go back when ready.');
      }
    }
  }

  Future<void> _confirmBoundaryAndSave() async {
    setState(() {
      _farmerConfirmed = true;
      _errorMessage = null;
    });
    if (widget.guest) {
      _cancelGpsStream();
      final check = FarmGeometry.validateAndMeasure(_vertices);
      if (!check.isValid) {
        setState(() => _errorMessage = check.errorMessage);
        return;
      }
      setState(() { _isSaving = true; _isPolygonClosed = true; });
      try {
        await _persistDraft(confirmed: true);
      } catch (_) {
        if (mounted) {
          setState(() {
            _isSaving = false;
            _errorMessage = L10n.get('Check phone storage.', 'ഫോണിലെ സ്ഥലം പരിശോധിക്കൂ.');
          });
        }
        return;
      }
      if (mounted) await _confirmAndSave(localOnly: true);
      return;
    }
    if (widget.saveDirectlyToBackend) {
      // The save endpoint validates the boundary and returns its measurements.
      _cancelGpsStream();
      final check = FarmGeometry.validateAndMeasure(_vertices);
      if (!check.isValid) {
        setState(() => _errorMessage = check.errorMessage);
        return;
      }
      setState(() {
        _isPolygonClosed = true;
        _isSaving = true;
        _statusBanner = null;
        _recoverableDraft = null;
        if (_mode == FarmMappingMode.gpsWalk) _walkPhase = GpsWalkPhase.reviewing;
      });
      try {
        await _persistDraft(pendingSync: true);
      } catch (_) {
        if (mounted) {
          setState(() {
            _isSaving = false;
            _errorMessage = L10n.get('Cannot save on this phone. Check storage.',
                'ഫോണിൽ സൂക്ഷിക്കാനായില്ല. സംഭരണ സ്ഥലം പരിശോധിക്കുക.');
          });
        }
        return;
      }
    } else {
      await _finishAndValidateBoundary();
    }
    if (!mounted || _errorMessage != null) return;
    await _confirmAndSave();
  }

  @override
  Widget build(BuildContext context) {
    final preview = FarmGeometry.validateAndMeasure(_vertices);
    final displayAcres = _serverMeasurement?.areaAcres ?? preview.areaAcres;
    final displayCents = _serverMeasurement?.areaCents ?? preview.areaCents;
    final displayHa = _serverMeasurement?.areaHa ?? preview.areaHa;
    final displaySqM = _serverMeasurement?.areaSqM ?? preview.areaSqM;
    final displayPerimeterM =
        _serverMeasurement?.perimeterM ?? preview.perimeterM;

    return Scaffold(
      backgroundColor: const Color(0xFFF8FBF5),
      appBar: AppBar(
        backgroundColor: Colors.green.shade800,
        foregroundColor: Colors.white,
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              L10n.get('Map plot', 'സ്ഥലം അളക്കുക'),
              style: const TextStyle(
                  fontSize: 17,
                  fontWeight: FontWeight.bold,
                  color: Colors.white),
            ),
            Text(
              widget.locationLabel.isNotEmpty
                  ? widget.locationLabel
                  : widget.plotName,
              style: const TextStyle(fontSize: 12, color: Colors.white70),
            ),
          ],
        ),
        actions: [
          IconButton(
            tooltip: L10n.get('Search location', 'സ്ഥലം തിരയുക'),
            icon: const Icon(Icons.search),
            onPressed: () => setState(() => _showSearchBar = !_showSearchBar),
          ),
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
      body: SafeArea(top: false, child: AbsorbPointer(
        absorbing: _isSaving || _isValidatingServer,
        child: Column(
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
                          L10n.get('Tap map', 'മാപ്പിൽ തൊടുക'),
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
                          L10n.get('GPS walk', 'നടന്ന് അളക്കുക'),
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
                if (_showSearchBar) ...[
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
                            contentPadding: const EdgeInsets.symmetric(
                                vertical: 8, horizontal: 10),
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
                                child: CircularProgressIndicator(
                                    strokeWidth: 2, color: Colors.white),
                              )
                            : Text(L10n.get('Go', 'പോകുക')),
                      ),
                    ],
                  ),
                ],
              ],
            ),
          ),

          if (_recoverableDraft != null && !_edited)
            Material(
              color: Colors.amber.shade50,
              child: Padding(
                padding:
                    const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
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
                        style: const TextStyle(
                            fontSize: 12, fontWeight: FontWeight.w600),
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
                    maxZoom: 23,
                    interactionOptions: const InteractionOptions(
                      flags: InteractiveFlag.all & ~InteractiveFlag.rotate,
                    ),
                    onTap: (_, latLng) => _onMapTap(latLng),
                    onPositionChanged: (cam, _) {
                      _currentCenter = cam.center;
                      _currentZoom = cam.zoom;
                    },
                  ),
                  children: [
                    TileLayer(
                      key: ValueKey(_layerType),
                      urlTemplate: MapTileConfig.urlFor(_layerType),
                      // Magnify existing imagery without requesting missing rural zoom-19 tiles.
                      maxNativeZoom: MapTileConfig.maxNativeZoomFor(_layerType),
                      maxZoom: 23,
                      userAgentPackageName: MapTileConfig.userAgentPackageName,
                      tileProvider: MapTileConfig.tileProviderOverride,
                    ),
                    if (_vertices.length >= 3)
                      PolygonLayer(
                        polygons: [
                          Polygon(
                            points: _vertices,
                            color: !preview.isValid
                                ? Colors.red.withValues(alpha: 0.22)
                                : Colors.green.withValues(alpha: 0.26),
                            borderColor:
                                !preview.isValid
                                    ? Colors.red.shade700
                                    : (_isPolygonClosed
                                        ? Colors.green.shade800
                                        : Colors.amber.shade700),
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
                                border:
                                    Border.all(color: Colors.white, width: 2.5),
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
                                  border:
                                      Border.all(color: Colors.white, width: 2),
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

                if (_mode == FarmMappingMode.manualMap && !_pendingSyncRetry) ...[
                  const Center(child: IgnorePointer(child: DecoratedBox(
                    decoration: BoxDecoration(color: Colors.black45,shape: BoxShape.circle),
                    child: Icon(Icons.add, color: Colors.white, size: 24),
                  ))),
                  Positioned(bottom: 34, right: 10, child: FloatingActionButton.small(
                    heroTag: null,
                    key: const Key('map_add_center'),
                    tooltip: L10n.get('Mark corner at crosshair','മധ്യത്തിൽ കോർണർ അടയാളപ്പെടുത്തുക'),
                    onPressed: () => _onMapTap(_mapController.camera.center),
                    child: const Icon(Icons.add_location_alt_outlined),
                  )),
                ],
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
                          final z = (_currentZoom + 1).clamp(3.0, 23.0);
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
                          final z = (_currentZoom - 1).clamp(3.0, 23.0);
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

                // Reference workflow instruction overlay.
                if (!_pendingSyncRetry && !_isSaving && _mode == FarmMappingMode.manualMap && _vertices.length < 3)
                Positioned(
                  left: 10,
                  right: 64,
                  top: 10,
                  child: Container(
                    padding:
                        const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                    decoration: BoxDecoration(
                      color: Colors.black.withValues(alpha: 0.72),
                      borderRadius: BorderRadius.circular(16),
                    ),
                    child: Text(
                      _statusBanner ??
                          L10n.get(
                            'Pinch to zoom. Tap a corner or align the crosshair and press the pin.',
                            'സാറ്റലൈറ്റ് മാപ്പിൽ നിങ്ങളുടെ കൃഷിയിടത്തിന്റെ ഓരോ മൂലയും ടാപ്പ് ചെയ്യുക.',
                          ),
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                          color: Colors.white,
                          fontSize: 11,
                          fontWeight: FontWeight.w600),
                    ),
                  ),
                ),
                if (_gpsBannerMessage != null ||
                    _walkPhase == GpsWalkPhase.recording)
                  Positioned(
                    left: 10,
                    right: 64,
                    top: 62,
                    child: Container(
                      padding: const EdgeInsets.symmetric(
                          horizontal: 10, vertical: 7),
                      decoration: BoxDecoration(
                        color: _poorAccuracyWarning
                            ? const Color(0xFFE68A00).withValues(alpha: 0.92)
                            : Colors.white.withValues(alpha: 0.94),
                        borderRadius: BorderRadius.circular(12),
                      ),
                      child: Text(
                        _walkPhase == GpsWalkPhase.recording
                            ? '${_gpsBannerMessage ?? L10n.get('GPS boundary recording', 'GPS അതിർത്തി രേഖപ്പെടുത്തുന്നു')} · ${_vertices.length} pts · ${_distanceWalkedM.toStringAsFixed(0)} m'
                            : _gpsBannerMessage!,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          color: _poorAccuracyWarning
                              ? Colors.white
                              : Colors.black87,
                          fontSize: 11,
                          fontWeight: FontWeight.w600,
                        ),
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
                      shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(10)),
                      child: Padding(
                        padding: const EdgeInsets.symmetric(
                            horizontal: 10, vertical: 6),
                        child: Row(
                          children: [
                            Expanded(
                              child: Text(
                                _movingSelectedVertex
                                    ? 'Tap new position on map for Corner #${_selectedVertexIndex! + 1}'
                                    : 'Corner #${_selectedVertexIndex! + 1} selected',
                                style: const TextStyle(
                                    fontSize: 12, fontWeight: FontWeight.w600),
                              ),
                            ),
                            TextButton(
                              onPressed: () =>
                                  setState(() => _movingSelectedVertex = true),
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
                    padding:
                        const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                    color: Colors.white.withValues(alpha: 0.8),
                    child: Text(
                      MapTileConfig.attributionFor(_layerType),
                      style:
                          const TextStyle(fontSize: 9, color: Colors.black87),
                    ),
                  ),
                ),
              ],
            ),
          ),

          // Reference area tiles and plot confirmation action sheet.
          Expanded(
            flex: 3,
            child: SingleChildScrollView(
              padding: const EdgeInsets.fromLTRB(12, 8, 12, 6),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (_mode == FarmMappingMode.gpsWalk) _buildGpsWalkControls(),
                  if (_vertices.isNotEmpty)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 6),
                      child: Text(
                        _isSaving
                            ? L10n.get('Saving plot…', 'സ്ഥലം സേവ് ചെയ്യുന്നു…')
                            : _pendingSyncRetry
                                ? L10n.get('Saved on this phone. Retry sync when online.',
                                    'ഫോണിൽ സൂക്ഷിച്ചു. ഇന്റർനെറ്റ് ലഭിക്കുമ്പോൾ വീണ്ടും ശ്രമിക്കുക.')
                                : L10n.get('Local Draft • ${_vertices.length} pts',
                                    'അടയാളപ്പെടുത്തിയ പോയിന്റുകൾ · ${_vertices.length}'),
                        key: const Key('boundary_point_count'),
                        style: TextStyle(
                          color: Colors.grey.shade700,
                          fontSize: 12,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                  if (_errorMessage != null && !_pendingSyncRetry) ...[
                    const SizedBox(height: 6),
                    Container(
                      padding: const EdgeInsets.all(8),
                      decoration: BoxDecoration(
                        color: Colors.red.shade50,
                        borderRadius: BorderRadius.circular(10),
                        border: Border.all(color: Colors.red.shade300),
                      ),
                      child: Text(_errorMessage!,
                          style: TextStyle(
                              color: Colors.red.shade900,
                              fontSize: 11,
                              fontWeight: FontWeight.w600)),
                    ),
                    if (_permissionIssue ==
                        FarmLocationPermissionState.deniedForever)
                      Align(
                        alignment: Alignment.centerRight,
                        child: TextButton.icon(
                          onPressed: _openLocationSettings,
                          icon: const Icon(Icons.settings_outlined),
                          label: const Text('Open App Settings'),
                        ),
                      ),
                  ],
                  if (_vertices.length >= 3 && _serverMeasurement == null)
                    Text(
                      L10n.get(
                        'Estimated area. The saved measurement may differ.',
                        'ഏകദേശ വിസ്തീർണ്ണം. സേവ് ചെയ്യുമ്പോൾ അളവ് മാറാം.',
                      ),
                      key: const Key('plot_area_preview_notice'),
                    ),
                  _buildReferenceAreaTiles(
                    acres: displayAcres,
                    cents: displayCents,
                    ha: displayHa,
                    sqm: displaySqM,
                    perimeterM: displayPerimeterM,
                  ),
                  const SizedBox(height: 7),
                  Row(
                    children: [
                      OutlinedButton.icon(
                        key: const Key('undo_point_btn'),
                        onPressed: _vertices.isEmpty ? null : _undoLastPoint,
                        icon: const Icon(Icons.undo, size: 17),
                        label: Text(L10n.get('Undo', 'തിരുത്തുക')),
                        style: OutlinedButton.styleFrom(
                            minimumSize: const Size(0, 44)),
                      ),
                      const SizedBox(width: 6),
                      OutlinedButton(
                        key: const Key('clear_boundary_btn'),
                        onPressed:
                            _vertices.isEmpty ? null : _confirmAndClearBoundary,
                        style: OutlinedButton.styleFrom(
                            minimumSize: const Size(44, 44),
                            padding: EdgeInsets.zero),
                        child: const Icon(Icons.delete_outline, size: 18),
                      ),
                      const SizedBox(width: 6),
                      Expanded(
                        child: ElevatedButton.icon(
                          key: const Key('finish_calculate_btn'),
                          onPressed: _vertices.length < 3 ||
                                  _isSaving ||
                                  _isValidatingServer
                              ? null
                              : _confirmBoundaryAndSave,
                          icon: (_isSaving || _isValidatingServer)
                              ? const SizedBox(
                                  width: 16,
                                  height: 16,
                                  child: CircularProgressIndicator(
                                      strokeWidth: 2, color: Colors.white))
                              : const Icon(Icons.check, size: 18),
                          label: Text(_pendingSyncRetry
                              ? L10n.get(
                                  'Retry sync', 'വീണ്ടും ശ്രമിക്കുക')
                              : _vertices.length < 3
                                  ? L10n.get('Mark 3 corners', '3 മൂലകൾ വേണം')
                                  : widget.guest
                                      ? L10n.get('Use plot', 'തിരഞ്ഞെടുക്കൂ')
                                      : L10n.get('Save plot', 'സേവ് ചെയ്യുക')),
                          style: ElevatedButton.styleFrom(
                            backgroundColor: Colors.green.shade800,
                            disabledBackgroundColor: Colors.grey.shade300,
                            foregroundColor: Colors.white,
                            minimumSize: const Size(0, 44),
                          ),
                        ),
                      ),
                    ],
                  ),
                  if (_pendingSyncRetry && widget.saveDirectlyToBackend && widget.plotId == null)
                    TextButton(
                      onPressed: () {
                        _farmerConfirmed = true;
                        _confirmAndSave(localOnly: true);
                      },
                      child: Text(L10n.get('Continue with draft', 'ഡ്രാഫ്റ്റുമായി തുടരുക')),
                    ),
                  const SizedBox(height: 4),
                  Text(
                    L10n.get(
                      'Note: Farmer-mapped boundaries are for farm planning only and do not constitute an official revenue survey record.',
                      'കർഷകർ അടയാളപ്പെടുത്തുന്ന അതിർത്തികൾ കൃഷി ആസൂത്രണത്തിനുള്ളതാണ്; ഔദ്യോഗിക ഭൂസർവേ രേഖയല്ല.',
                    ),
                    style: TextStyle(
                        fontSize: 10,
                        color: Colors.grey.shade600,
                        height: 1.15),
                  ),
                ],
              ),
            ),
          ),
        ],
      ))),
    );
  }

  Widget _buildReferenceAreaTiles({
    required double acres,
    required double cents,
    required double ha,
    required double sqm,
    required double perimeterM,
  }) {
    Widget measure(String key, String value, String unit) => Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(value, key: Key(key), style: const TextStyle(
          fontWeight: FontWeight.bold, color: Color(0xff165730))),
        const SizedBox(width: 4),
        Text(unit),
      ],
    );
    return Wrap(spacing: 14, runSpacing: 6, children: [
      measure('area_acres_value', acres.toStringAsFixed(3), L10n.get('acres','ഏക്കർ')),
      measure('area_cents_value', cents.toStringAsFixed(1), L10n.get('cents','സെന്റ്')),
      measure('area_ha_value', ha.toStringAsFixed(4), 'ha'),
      measure('area_sqm_value', sqm.toStringAsFixed(1), 'm²'),
      measure('perimeter_m_value', perimeterM.toStringAsFixed(1), L10n.get('m around','മീ ചുറ്റളവ്')),
    ]);
  }

  Widget _buildGpsWalkControls() {
    return Wrap(
      spacing: 8,
      runSpacing: 6,
      children: [
        if (_walkPhase != GpsWalkPhase.recording)
          ElevatedButton.icon(
            key: const Key('gps_start_walk_btn'),
            onPressed: _startGpsWalk,
            icon: Icon(_walkPhase == GpsWalkPhase.paused
                ? Icons.play_arrow
                : Icons.directions_walk),
            label: Text(_walkPhase == GpsWalkPhase.paused
                ? L10n.get('Resume', 'തുടരുക')
                : L10n.get('Start Walk', 'നടത്തം തുടങ്ങുക')),
            style: ElevatedButton.styleFrom(
                backgroundColor: Colors.green.shade700),
          ),
        if (_walkPhase == GpsWalkPhase.recording) ...[
          OutlinedButton.icon(
            key: const Key('gps_pause_walk_btn'),
            onPressed: _pauseGpsWalk,
            icon: const Icon(Icons.pause),
            label: Text(L10n.get('Pause', 'നിർത്തുക')),
          ),
          ElevatedButton.icon(
            key: const Key('gps_stop_walk_btn'),
            onPressed: _stopGpsWalkForReview,
            icon: const Icon(Icons.stop),
            label: Text(L10n.get('Stop & Review', 'നിർത്തി പരിശോധിക്കുക')),
            style: ElevatedButton.styleFrom(
                backgroundColor: Colors.orange.shade800),
          ),
        ],
        if (_walkPhase == GpsWalkPhase.paused)
          OutlinedButton.icon(
            key: const Key('gps_resume_walk_btn'),
            onPressed: _resumeGpsWalk,
            icon: const Icon(Icons.play_arrow),
            label: Text(L10n.get('Resume', 'തുടരുക')),
          ),
        if (_lastAccuracyM != null)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 14),
            child: Text(
              'GPS accuracy: ${_lastAccuracyM!.toStringAsFixed(1)} m',
              style: TextStyle(
                fontSize: 12,
                color: _gpsSignalLost
                    ? Colors.red.shade700
                    : Colors.green.shade800,
                fontWeight: FontWeight.w600,
              ),
            ),
          ),
      ],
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
