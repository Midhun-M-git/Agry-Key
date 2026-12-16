import 'package:flutter_map/flutter_map.dart';

enum FarmMapLayerType {
  satellite,
  standard,
}

/// Configurable tile provider abstraction isolating map imagery URLs and test overrides.
class MapTileConfig {
  const MapTileConfig._();

  static const String userAgentPackageName = 'com.example.agrikey';

  /// Satellite imagery layer (defaults to public Esri World Imagery; configurable at build time).
  /// Note: OpenStreetMap standard tiles are street maps only and are NOT used as satellite tiles.
  static const String satelliteTileUrl = String.fromEnvironment(
    'MAP_SATELLITE_TILE_URL',
    defaultValue:
        'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
  );

  /// Optional standard map layer (OpenStreetMap).
  static const String standardTileUrl = String.fromEnvironment(
    'MAP_STANDARD_TILE_URL',
    defaultValue: 'https://tile.openstreetmap.org/{z}/{y}/{x}.png',
  );

  /// Optional override allowing tests/custom providers to supply a custom [TileProvider].
  static TileProvider? tileProviderOverride;

  static String urlFor(FarmMapLayerType layer) {
    return layer == FarmMapLayerType.satellite ? satelliteTileUrl : standardTileUrl;
  }

  /// Sharpest zoom level reliably populated without Esri placeholder tiles.
  /// Rural Kerala Esri World Imagery returns "Map data not yet available" (2521-byte)
  /// tiles at zoom 19 while zoom 18 is populated; flutter_map over-zooms cleanly to maxZoom.
  static int maxNativeZoomFor(FarmMapLayerType layer) {
    return layer == FarmMapLayerType.satellite ? 18 : 19;
  }

  static String attributionFor(FarmMapLayerType layer) {
    return layer == FarmMapLayerType.satellite
        ? 'Satellite: Esri, Maxar, Earthstar Geographics'
        : 'Map data © OpenStreetMap contributors';
  }
}
