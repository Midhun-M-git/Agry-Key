import 'dart:math' as math;
import 'package:latlong2/latlong.dart';

/// Canonical Indian agricultural conversion constants (Section 3.1 / Backend sync).
class FarmAreaConstants {
  const FarmAreaConstants._();

  static const double sqMetresPerAcre = 4046.8564224;
  static const double sqMetresPerHectare = 10000.0;
  static const double centsPerAcre = 100.0;
  static const double acresPerHectare = 2.47105381;
  static const double earthRadiusMetres = 6378137.0; // WGS84 semi-major axis
  static const double minFarmlandAreaSqM = 1.0;
  static const double maxSinglePlotAreaSqM = 100000000.0; // 10,000 ha
  static const int maxPolygonVertices = 2000;
}

class FarmGeometryValidationResult {
  final bool isValid;
  final String? errorMessage;
  final double areaSqM;
  final double areaAcres;
  final double areaCents;
  final double areaHa;
  final double perimeterM;
  final LatLng? centroid;

  const FarmGeometryValidationResult({
    required this.isValid,
    this.errorMessage,
    this.areaSqM = 0.0,
    this.areaAcres = 0.0,
    this.areaCents = 0.0,
    this.areaHa = 0.0,
    this.perimeterM = 0.0,
    this.centroid,
  });
}

class GpsWalkFilterConfig {
  final double maxAcceptableAccuracyMetres;
  final double poorAccuracyWarningThresholdMetres;
  final double minDistanceBetweenPointsMetres;
  final double maxRealisticSpeedMetresPerSecond;
  final int samplingIntervalSeconds;

  const GpsWalkFilterConfig({
    this.maxAcceptableAccuracyMetres = 25.0,
    this.poorAccuracyWarningThresholdMetres = 12.0,
    this.minDistanceBetweenPointsMetres = 3.0,
    this.maxRealisticSpeedMetresPerSecond = 12.0,
    this.samplingIntervalSeconds = 2,
  });
}

class GpsWalkPointDecision {
  final bool accepted;
  final String? rejectionReason;
  final bool poorAccuracyWarning;
  final double stepDistanceMetres;

  const GpsWalkPointDecision({
    required this.accepted,
    this.rejectionReason,
    this.poorAccuracyWarning = false,
    this.stepDistanceMetres = 0.0,
  });
}

class FarmGeometry {
  const FarmGeometry._();

  static const Distance _distanceCalc = Distance();

  static bool isValidCoordinate(double lat, double lon) {
    if (!lat.isFinite || !lon.isFinite) return false;
    if (lat < -90.0 || lat > 90.0 || lon < -180.0 || lon > 180.0) return false;
    if (lat.abs() < 1e-6 && lon.abs() < 1e-6) return false;
    return true;
  }

  static double distanceMetres(LatLng a, LatLng b) {
    return _distanceCalc.as(LengthUnit.Meter, a, b);
  }

  static double polylineLengthMetres(List<LatLng> points, {bool closed = false}) {
    if (points.length < 2) return 0.0;
    double total = 0.0;
    for (var i = 0; i < points.length - 1; i++) {
      total += distanceMetres(points[i], points[i + 1]);
    }
    if (closed && points.length >= 3) {
      total += distanceMetres(points.last, points.first);
    }
    return total;
  }

  /// Spherical-excess geodesic polygon area on WGS84 sphere (for instant client preview;
  /// backend Geodesic.WGS84 produces the authoritative saved ellipsoidal calculation).
  static double geodesicAreaSqMetres(List<LatLng> points) {
    if (points.length < 3) return 0.0;
    const double r = FarmAreaConstants.earthRadiusMetres;
    double sum = 0.0;
    final n = points.length;
    for (var i = 0; i < n; i++) {
      final p1 = points[i];
      final p2 = points[(i + 1) % n];
      final lat1 = p1.latitudeInRad;
      final lon1 = p1.longitudeInRad;
      final lat2 = p2.latitudeInRad;
      final lon2 = p2.longitudeInRad;
      sum += (lon2 - lon1) * (2.0 + math.sin(lat1) + math.sin(lat2));
    }
    return (sum * r * r / 2.0).abs();
  }

  static LatLng? polygonCentroid(List<LatLng> points) {
    if (points.isEmpty) return null;
    if (points.length < 3) {
      final avgLat = points.map((p) => p.latitude).reduce((a, b) => a + b) / points.length;
      final avgLon = points.map((p) => p.longitude).reduce((a, b) => a + b) / points.length;
      return LatLng(avgLat, avgLon);
    }
    double twiceArea = 0.0;
    double cx = 0.0;
    double cy = 0.0;
    for (var i = 0; i < points.length; i++) {
      final p1 = points[i];
      final p2 = points[(i + 1) % points.length];
      final cross = p1.longitude * p2.latitude - p2.longitude * p1.latitude;
      twiceArea += cross;
      cx += (p1.longitude + p2.longitude) * cross;
      cy += (p1.latitude + p2.latitude) * cross;
    }
    if (twiceArea.abs() < 1e-12) {
      final avgLat = points.map((p) => p.latitude).reduce((a, b) => a + b) / points.length;
      final avgLon = points.map((p) => p.longitude).reduce((a, b) => a + b) / points.length;
      return LatLng(avgLat, avgLon);
    }
    final factor = 1.0 / (3.0 * twiceArea);
    return LatLng(cy * factor, cx * factor);
  }

  static double _cross(double ox, double oy, double ax, double ay, double bx, double by) {
    return (ax - ox) * (by - oy) - (ay - oy) * (bx - ox);
  }

  static bool _onSeg(double px, double py, double qx, double qy, double rx, double ry) {
    const eps = 1e-12;
    return qx >= math.min(px, rx) - eps &&
        qx <= math.max(px, rx) + eps &&
        qy >= math.min(py, ry) - eps &&
        qy <= math.max(py, ry) + eps;
  }

  static bool _segmentsIntersect(
    double p1x,
    double p1y,
    double q1x,
    double q1y,
    double p2x,
    double p2y,
    double q2x,
    double q2y,
  ) {
    const eps = 1e-12;
    final d1 = _cross(p2x, p2y, q2x, q2y, p1x, p1y);
    final d2 = _cross(p2x, p2y, q2x, q2y, q1x, q1y);
    final d3 = _cross(p1x, p1y, q1x, q1y, p2x, p2y);
    final d4 = _cross(p1x, p1y, q1x, q1y, q2x, q2y);

    if (((d1 > eps && d2 < -eps) || (d1 < -eps && d2 > eps)) &&
        ((d3 > eps && d4 < -eps) || (d3 < -eps && d4 > eps))) {
      return true;
    }
    if (d1.abs() <= eps && _onSeg(p2x, p2y, p1x, p1y, q2x, q2y)) return true;
    if (d2.abs() <= eps && _onSeg(p2x, p2y, q1x, q1y, q2x, q2y)) return true;
    if (d3.abs() <= eps && _onSeg(p1x, p1y, p2x, p2y, q1x, q1y)) return true;
    if (d4.abs() <= eps && _onSeg(p1x, p1y, q2x, q2y, q1x, q1y)) return true;
    return false;
  }

  static bool hasSelfIntersection(List<LatLng> vertices) {
    final n = vertices.length;
    if (n < 4) return false;
    final meanLatRad =
        vertices.map((v) => v.latitudeInRad).reduce((a, b) => a + b) / n;
    final cosLat = math.max(0.05, math.cos(meanLatRad).abs());
    final px = vertices.map((v) => v.longitude * cosLat).toList();
    final py = vertices.map((v) => v.latitude).toList();

    for (var i = 0; i < n; i++) {
      final iNext = (i + 1) % n;
      for (var j = i + 1; j < n; j++) {
        final jNext = (j + 1) % n;
        if (j == iNext || i == jNext) continue;
        if (_segmentsIntersect(
          px[i],
          py[i],
          px[iNext],
          py[iNext],
          px[j],
          py[j],
          px[jNext],
          py[jNext],
        )) {
          return true;
        }
      }
    }
    return false;
  }

  static FarmGeometryValidationResult validateAndMeasure(List<LatLng> vertices) {
    if (vertices.length > FarmAreaConstants.maxPolygonVertices) {
      return const FarmGeometryValidationResult(
        isValid: false,
        errorMessage: 'Boundary exceeds maximum allowed vertices (2000).',
      );
    }
    for (var i = 0; i < vertices.length; i++) {
      final v = vertices[i];
      if (!isValidCoordinate(v.latitude, v.longitude)) {
        return FarmGeometryValidationResult(
          isValid: false,
          errorMessage: 'Boundary point #${i + 1} has invalid coordinates.',
        );
      }
      if (i > 0 && distanceMetres(vertices[i - 1], v) < 0.05) {
        return FarmGeometryValidationResult(
          isValid: false,
          errorMessage: 'Duplicate consecutive points detected at #$i and #${i + 1}.',
        );
      }
    }

    if (vertices.length < 3) {
      return FarmGeometryValidationResult(
        isValid: false,
        errorMessage: 'Mark at least 3 boundary corners to calculate area.',
        perimeterM: polylineLengthMetres(vertices),
        centroid: polygonCentroid(vertices),
      );
    }

    if (distanceMetres(vertices.first, vertices.last) < 0.05) {
      return const FarmGeometryValidationResult(
        isValid: false,
        errorMessage: 'Last point duplicates the first corner; remove the duplicate closing point.',
      );
    }

    final perimeterM = polylineLengthMetres(vertices, closed: true);
    if (hasSelfIntersection(vertices)) {
      return FarmGeometryValidationResult(
        isValid: false,
        errorMessage: 'Boundary lines cross each other. Undo or move crossing corners.',
        perimeterM: perimeterM,
        centroid: polygonCentroid(vertices),
      );
    }

    final areaSqM = geodesicAreaSqMetres(vertices);
    if (!areaSqM.isFinite || areaSqM < FarmAreaConstants.minFarmlandAreaSqM) {
      return FarmGeometryValidationResult(
        isValid: false,
        errorMessage: 'Enclosed plot area is too small or points lie in a straight line.',
        perimeterM: perimeterM,
        centroid: polygonCentroid(vertices),
      );
    }
    if (areaSqM > FarmAreaConstants.maxSinglePlotAreaSqM) {
      return FarmGeometryValidationResult(
        isValid: false,
        errorMessage: 'Measured area exceeds 10,000 ha single-plot limit.',
        perimeterM: perimeterM,
        centroid: polygonCentroid(vertices),
      );
    }

    final areaAcres = areaSqM / FarmAreaConstants.sqMetresPerAcre;
    final areaCents = areaAcres * FarmAreaConstants.centsPerAcre;
    final areaHa = areaSqM / FarmAreaConstants.sqMetresPerHectare;

    return FarmGeometryValidationResult(
      isValid: true,
      areaSqM: areaSqM,
      areaAcres: areaAcres,
      areaCents: areaCents,
      areaHa: areaHa,
      perimeterM: perimeterM,
      centroid: polygonCentroid(vertices),
    );
  }

  /// Evaluates a streaming GPS point against configurable accuracy, distance, and jump thresholds.
  static GpsWalkPointDecision evaluateGpsSample({
    required LatLng candidate,
    required double? accuracyMetres,
    required DateTime timestamp,
    LatLng? previousAccepted,
    DateTime? previousTimestamp,
    GpsWalkFilterConfig config = const GpsWalkFilterConfig(),
  }) {
    if (!isValidCoordinate(candidate.latitude, candidate.longitude)) {
      return const GpsWalkPointDecision(
        accepted: false,
        rejectionReason: 'Invalid GPS coordinate received.',
      );
    }
    if (accuracyMetres != null && accuracyMetres.isFinite) {
      if (accuracyMetres > config.maxAcceptableAccuracyMetres) {
        return GpsWalkPointDecision(
          accepted: false,
          poorAccuracyWarning: true,
          rejectionReason:
              'GPS accuracy (${accuracyMetres.toStringAsFixed(1)} m) is worse than ${config.maxAcceptableAccuracyMetres.toStringAsFixed(0)} m threshold.',
        );
      }
    }
    final poorWarn = accuracyMetres != null &&
        accuracyMetres.isFinite &&
        accuracyMetres > config.poorAccuracyWarningThresholdMetres;

    if (previousAccepted == null) {
      return GpsWalkPointDecision(
        accepted: true,
        poorAccuracyWarning: poorWarn,
        stepDistanceMetres: 0.0,
      );
    }

    final dist = distanceMetres(previousAccepted, candidate);
    if (dist < config.minDistanceBetweenPointsMetres) {
      return GpsWalkPointDecision(
        accepted: false,
        poorAccuracyWarning: poorWarn,
        rejectionReason: 'Movement below ${config.minDistanceBetweenPointsMetres.toStringAsFixed(1)} m filter.',
        stepDistanceMetres: dist,
      );
    }

    if (previousTimestamp != null) {
      final elapsedSeconds =
          timestamp.difference(previousTimestamp).inMilliseconds / 1000.0;
      if (elapsedSeconds < -1.0) {
        return const GpsWalkPointDecision(
          accepted: false,
          rejectionReason: 'Ignored stale cached GPS coordinate older than previous point.',
        );
      }
      if (elapsedSeconds > 0.25) {
        final speed = dist / elapsedSeconds;
        if (speed > config.maxRealisticSpeedMetresPerSecond && dist > 15.0) {
          return GpsWalkPointDecision(
            accepted: false,
            poorAccuracyWarning: poorWarn,
            rejectionReason: 'Filtered sudden GPS jump (${dist.toStringAsFixed(0)} m).',
            stepDistanceMetres: dist,
          );
        }
      }
    }

    return GpsWalkPointDecision(
      accepted: true,
      poorAccuracyWarning: poorWarn,
      stepDistanceMetres: dist,
    );
  }

  /// Encodes ordered (lat, lon) vertices as closed GeoJSON Polygon ([longitude, latitude]).
  static Map<String, dynamic> toGeoJsonPolygon(List<LatLng> vertices) {
    final ring = vertices
        .map((v) => [
              double.parse(v.longitude.toStringAsFixed(8)),
              double.parse(v.latitude.toStringAsFixed(8)),
            ])
        .toList();
    if (ring.isNotEmpty) {
      ring.add(List<double>.from(ring.first));
    }
    return {
      'type': 'Polygon',
      'coordinates': [ring],
    };
  }

  /// Parses GeoJSON Polygon ([longitude, latitude]) back into open [LatLng] vertices.
  static List<LatLng> fromGeoJsonPolygon(Map<String, dynamic>? geojson) {
    if (geojson == null) return const [];
    final coords = geojson['coordinates'];
    if (coords is! List || coords.isEmpty) return const [];
    final outer = coords.first;
    if (outer is! List || outer.length < 3) return const [];
    final parsed = <LatLng>[];
    for (final pt in outer) {
      if (pt is List && pt.length >= 2) {
        final lon = (pt[0] as num?)?.toDouble();
        final lat = (pt[1] as num?)?.toDouble();
        if (lat != null && lon != null && isValidCoordinate(lat, lon)) {
          parsed.add(LatLng(lat, lon));
        }
      }
    }
    if (parsed.length >= 2 && distanceMetres(parsed.first, parsed.last) < 0.05) {
      parsed.removeLast();
    }
    return parsed;
  }
}
