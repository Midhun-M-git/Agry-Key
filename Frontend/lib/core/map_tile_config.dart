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

  static String attributionFor(FarmMapLayerType layer) {
    return layer == FarmMapLayerType.satellite
        ? 'Satellite: Esri, Maxar, Earthstar Geographics'
        : 'Map data © OpenStreetMap contributors';
  }
}
