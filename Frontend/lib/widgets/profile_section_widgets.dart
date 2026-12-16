import 'package:flutter/material.dart';

/// Shared palette tokens aligned with AGRI KEY's forest-green identity.
class ProfilePalette {
  const ProfilePalette._();

  static const Color forestGreen = Color(0xFF1B5E20);
  static const Color leafGreen = Color(0xFF2E7D32);
  static const Color mintAccent = Color(0xFFE8F5E9);
  static const Color mintBorder = Color(0xFFD5EAD8);
  static const Color pageSurface = Color(0xFFF4FAF4);
  static const Color cardSurface = Color(0xFFFFFFFF);
  static const Color warmOrderSurface = Color(0xFFFFF8E8);
  static const Color warmOrderBorder = Color(0xFFF3E2B8);
  static const Color inkPrimary = Color(0xFF142A1B);
  static const Color inkSecondary = Color(0xFF526658);
}

/// Reusable rounded header card showing avatar, farmer name, role, location, and Edit button.
class ProfileHeaderCard extends StatelessWidget {
  final String displayName;
  final String roleLabel;
  final String locationLabel;
  final String editLabel;
  final VoidCallback onEditTap;

  const ProfileHeaderCard({
    super.key,
    required this.displayName,
    required this.roleLabel,
    required this.locationLabel,
    required this.editLabel,
    required this.onEditTap,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: ProfilePalette.cardSurface.withValues(alpha: 0.96),
        borderRadius: BorderRadius.circular(22),
        border: Border.all(color: ProfilePalette.mintBorder),
        boxShadow: [
          BoxShadow(
            color: ProfilePalette.forestGreen.withValues(alpha: 0.08),
            blurRadius: 18,
            offset: const Offset(0, 8),
          ),
        ],
      ),
      child: LayoutBuilder(
        builder: (context, constraints) {
          final isCompact = constraints.maxWidth < 340 ||
              MediaQuery.textScalerOf(context).scale(14) > 20;
          final avatar = Container(
            padding: const EdgeInsets.all(3),
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: ProfilePalette.cardSurface,
              border: Border.all(color: ProfilePalette.leafGreen, width: 2.5),
              boxShadow: [
                BoxShadow(
                  color: ProfilePalette.forestGreen.withValues(alpha: 0.14),
                  blurRadius: 10,
                  offset: const Offset(0, 4),
                ),
              ],
            ),
            child: CircleAvatar(
              radius: isCompact ? 30 : 36,
              backgroundColor: ProfilePalette.mintAccent,
              child: Icon(
                Icons.person_rounded,
                size: isCompact ? 34 : 40,
                color: ProfilePalette.forestGreen,
              ),
            ),
          );

          final infoColumn = Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                displayName,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(
                  fontSize: 21,
                  fontWeight: FontWeight.w800,
                  color: ProfilePalette.inkPrimary,
                  height: 1.2,
                ),
              ),
              const SizedBox(height: 6),
              Wrap(
                spacing: 8,
                runSpacing: 6,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 10,
                      vertical: 4,
                    ),
                    decoration: BoxDecoration(
                      color: ProfilePalette.mintAccent,
                      borderRadius: BorderRadius.circular(20),
                      border: Border.all(color: ProfilePalette.mintBorder),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Icon(
                          Icons.agriculture_rounded,
                          size: 14,
                          color: ProfilePalette.leafGreen,
                        ),
                        const SizedBox(width: 5),
                        Flexible(
                          child: Text(
                            roleLabel,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                              fontSize: 12.5,
                              fontWeight: FontWeight.w700,
                              color: ProfilePalette.forestGreen,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Padding(
                    padding: EdgeInsets.only(top: 2),
                    child: Icon(
                      Icons.location_on_rounded,
                      size: 16,
                      color: ProfilePalette.leafGreen,
                    ),
                  ),
                  const SizedBox(width: 4),
                  Expanded(
                    child: Text(
                      locationLabel,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        fontSize: 13.5,
                        fontWeight: FontWeight.w500,
                        color: ProfilePalette.inkSecondary,
                      ),
                    ),
                  ),
                ],
              ),
            ],
          );

          final editButton = OutlinedButton.icon(
            onPressed: onEditTap,
            icon: const Icon(Icons.edit_outlined, size: 16),
            label: Text(
              editLabel,
              style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13),
            ),
            style: OutlinedButton.styleFrom(
              foregroundColor: ProfilePalette.forestGreen,
              backgroundColor: ProfilePalette.cardSurface,
              side: const BorderSide(
                color: ProfilePalette.mintBorder,
                width: 1.5,
              ),
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              minimumSize: const Size(0, 38),
              tapTargetSize: MaterialTapTargetSize.shrinkWrap,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(20),
              ),
            ),
          );

          if (isCompact) {
            return Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                SizedBox(
                  width: double.infinity,
                  child: Wrap(
                    alignment: WrapAlignment.spaceBetween,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    spacing: 12,
                    runSpacing: 10,
                    children: [avatar, editButton],
                  ),
                ),
                const SizedBox(height: 12),
                infoColumn,
              ],
            );
          }

          return Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              avatar,
              const SizedBox(width: 14),
              Expanded(child: infoColumn),
              const SizedBox(width: 8),
              editButton,
            ],
          );
        },
      ),
    );
  }
}

/// Clean rounded card summarizing the farmer's saved farm details without fabricated data.
class ProfileFarmCard extends StatelessWidget {
  final String title;
  final String farmNameLabel;
  final String? farmName;
  final String farmLocationLabel;
  final String? farmLocation;
  final String mainCropLabel;
  final String? mainCrop;
  final String landAreaLabel;
  final String? landArea;
  final String cropsGrownLabel;
  final String? cropCount;
  final String emptyMessage;
  final String addDetailsLabel;
  final VoidCallback onAddOrEditTap;

  const ProfileFarmCard({
    super.key,
    required this.title,
    required this.farmNameLabel,
    this.farmName,
    required this.farmLocationLabel,
    this.farmLocation,
    required this.mainCropLabel,
    this.mainCrop,
    required this.landAreaLabel,
    this.landArea,
    required this.cropsGrownLabel,
    this.cropCount,
    required this.emptyMessage,
    required this.addDetailsLabel,
    required this.onAddOrEditTap,
  });

  @override
  Widget build(BuildContext context) {
    final hasName = farmName != null && farmName!.trim().isNotEmpty;
    final hasLocation = farmLocation != null && farmLocation!.trim().isNotEmpty;
    final hasMainCrop = mainCrop != null && mainCrop!.trim().isNotEmpty;
    final hasArea = landArea != null && landArea!.trim().isNotEmpty;
    final hasCropCount = cropCount != null && cropCount!.trim().isNotEmpty;
    final hasAnyDetails =
        hasName || hasLocation || hasMainCrop || hasArea || hasCropCount;

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: ProfilePalette.cardSurface,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: ProfilePalette.mintBorder),
        boxShadow: [
          BoxShadow(
            color: ProfilePalette.forestGreen.withValues(alpha: 0.06),
            blurRadius: 14,
            offset: const Offset(0, 6),
          ),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          LayoutBuilder(
            builder: (context, constraints) {
              final titleRow = Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Container(
                    padding: const EdgeInsets.all(7),
                    decoration: BoxDecoration(
                      color: ProfilePalette.mintAccent,
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: const Icon(
                      Icons.eco_rounded,
                      size: 20,
                      color: ProfilePalette.leafGreen,
                    ),
                  ),
                  const SizedBox(width: 10),
                  Flexible(
                    child: Text(
                      title,
                      style: const TextStyle(
                        fontSize: 18,
                        fontWeight: FontWeight.w800,
                        color: ProfilePalette.inkPrimary,
                      ),
                    ),
                  ),
                ],
              );

              final actionButton = TextButton.icon(
                onPressed: onAddOrEditTap,
                icon: Icon(
                  hasAnyDetails ? Icons.tune_rounded : Icons.add_rounded,
                  size: 17,
                ),
                label: Text(
                  addDetailsLabel,
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
                style: TextButton.styleFrom(
                  foregroundColor: ProfilePalette.forestGreen,
                  padding: const EdgeInsets.symmetric(
                    horizontal: 10,
                    vertical: 6,
                  ),
                  minimumSize: const Size(0, 36),
                  tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                ),
              );

              if (constraints.maxWidth < 290 ||
                  MediaQuery.textScalerOf(context).scale(14) > 20) {
                return SizedBox(
                  width: double.infinity,
                  child: Wrap(
                    alignment: WrapAlignment.spaceBetween,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    spacing: 8,
                    runSpacing: 6,
                    children: [titleRow, actionButton],
                  ),
                );
              }

              return Row(
                children: [
                  Expanded(child: titleRow),
                  const SizedBox(width: 8),
                  actionButton,
                ],
              );
            },
          ),
          const SizedBox(height: 12),
          if (!hasAnyDetails)
            InkWell(
              onTap: onAddOrEditTap,
              borderRadius: BorderRadius.circular(14),
              child: Container(
                width: double.infinity,
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(
                  color: ProfilePalette.pageSurface,
                  borderRadius: BorderRadius.circular(14),
                  border: Border.all(color: ProfilePalette.mintBorder),
                ),
                child: Row(
                  children: [
                    const Icon(
                      Icons.agriculture_outlined,
                      color: ProfilePalette.leafGreen,
                      size: 24,
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Text(
                        emptyMessage,
                        style: const TextStyle(
                          fontSize: 14.5,
                          fontWeight: FontWeight.w600,
                          color: ProfilePalette.inkSecondary,
                        ),
                      ),
                    ),
                    const Icon(
                      Icons.chevron_right_rounded,
                      color: ProfilePalette.leafGreen,
                    ),
                  ],
                ),
              ),
            )
          else ...[
            if (hasName || hasLocation) ...[
              Container(
                width: double.infinity,
                padding: const EdgeInsets.symmetric(
                  horizontal: 12,
                  vertical: 10,
                ),
                decoration: BoxDecoration(
                  color: ProfilePalette.pageSurface,
                  borderRadius: BorderRadius.circular(14),
                ),
                child: Wrap(
                  spacing: 16,
                  runSpacing: 8,
                  children: [
                    if (hasName)
                      _FarmMetaRow(
                        icon: Icons.home_work_outlined,
                        label: farmNameLabel,
                        value: farmName!.trim(),
                      ),
                    if (hasLocation)
                      _FarmMetaRow(
                        icon: Icons.place_outlined,
                        label: farmLocationLabel,
                        value: farmLocation!.trim(),
                      ),
                  ],
                ),
              ),
              if (hasMainCrop || hasArea || hasCropCount)
                const SizedBox(height: 12),
            ],
            if (hasMainCrop || hasArea || hasCropCount)
              LayoutBuilder(
                builder: (context, constraints) {
                  final items = <Widget>[
                    if (hasMainCrop)
                      _FarmStatPill(
                        icon: Icons.grass_rounded,
                        label: mainCropLabel,
                        value: mainCrop!.trim(),
                      ),
                    if (hasArea)
                      _FarmStatPill(
                        icon: Icons.map_outlined,
                        label: landAreaLabel,
                        value: landArea!.trim(),
                      ),
                    if (hasCropCount)
                      _FarmStatPill(
                        icon: Icons.spa_outlined,
                        label: cropsGrownLabel,
                        value: cropCount!.trim(),
                      ),
                  ];

                  final useColumn = constraints.maxWidth < 300 ||
                      MediaQuery.textScalerOf(context).scale(14) > 20;
                  if (useColumn) {
                    return Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        for (var i = 0; i < items.length; i++) ...[
                          if (i > 0) const SizedBox(height: 8),
                          items[i],
                        ],
                      ],
                    );
                  }
                  return Row(
                    children: [
                      for (var i = 0; i < items.length; i++) ...[
                        if (i > 0) const SizedBox(width: 8),
                        Expanded(child: items[i]),
                      ],
                    ],
                  );
                },
              ),
          ],
        ],
      ),
    );
  }
}

class _FarmMetaRow extends StatelessWidget {
  final IconData icon;
  final String label;
  final String value;

  const _FarmMetaRow({
    required this.icon,
    required this.label,
    required this.value,
  });

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Icon(icon, size: 16, color: ProfilePalette.leafGreen),
        const SizedBox(width: 6),
        Flexible(
          child: Text(
            '$label: $value',
            style: const TextStyle(
              fontSize: 13.5,
              fontWeight: FontWeight.w600,
              color: ProfilePalette.inkPrimary,
            ),
          ),
        ),
      ],
    );
  }
}

class _FarmStatPill extends StatelessWidget {
  final IconData icon;
  final String label;
  final String value;

  const _FarmStatPill({
    required this.icon,
    required this.label,
    required this.value,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 10),
      decoration: BoxDecoration(
        color: ProfilePalette.mintAccent.withValues(alpha: 0.55),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: ProfilePalette.mintBorder),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 20, color: ProfilePalette.leafGreen),
          const SizedBox(height: 4),
          Text(
            label,
            textAlign: TextAlign.center,
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: const TextStyle(
              fontSize: 11.5,
              fontWeight: FontWeight.w600,
              color: ProfilePalette.inkSecondary,
            ),
          ),
          const SizedBox(height: 4),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
            decoration: BoxDecoration(
              color: ProfilePalette.cardSurface,
              borderRadius: BorderRadius.circular(10),
            ),
            child: Text(
              value,
              textAlign: TextAlign.center,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(
                fontSize: 13.5,
                fontWeight: FontWeight.w800,
                color: ProfilePalette.forestGreen,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// Large, farmer-friendly quick action navigation card (e.g. My Orders, Help & Support).
class ProfileQuickActionCard extends StatelessWidget {
  final IconData icon;
  final Color iconColor;
  final Color surfaceColor;
  final Color borderColor;
  final String title;
  final String subtitle;
  final VoidCallback onTap;

  const ProfileQuickActionCard({
    super.key,
    required this.icon,
    required this.iconColor,
    required this.surfaceColor,
    required this.borderColor,
    required this.title,
    required this.subtitle,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return Material(
      color: surfaceColor,
      borderRadius: BorderRadius.circular(18),
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(18),
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(18),
            border: Border.all(color: borderColor),
            boxShadow: [
              BoxShadow(
                color: ProfilePalette.forestGreen.withValues(alpha: 0.05),
                blurRadius: 10,
                offset: const Offset(0, 4),
              ),
            ],
          ),
          child: Row(
            children: [
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: ProfilePalette.cardSurface,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Icon(icon, color: iconColor, size: 24),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text(
                      title,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        fontSize: 15,
                        fontWeight: FontWeight.w800,
                        color: ProfilePalette.inkPrimary,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      subtitle,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        fontSize: 12,
                        color: ProfilePalette.inkSecondary,
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 4),
              const Icon(
                Icons.chevron_right_rounded,
                color: ProfilePalette.inkSecondary,
                size: 20,
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Simple, well-spaced account menu row with large tap target and clear description.
class ProfileMenuTile extends StatelessWidget {
  final IconData icon;
  final String title;
  final String subtitle;
  final String? trailingBadge;
  final VoidCallback onTap;

  const ProfileMenuTile({
    super.key,
    required this.icon,
    required this.title,
    required this.subtitle,
    this.trailingBadge,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return Material(
      color: ProfilePalette.cardSurface,
      borderRadius: BorderRadius.circular(16),
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(16),
        child: Container(
          constraints: const BoxConstraints(minHeight: 68),
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: ProfilePalette.mintBorder),
            boxShadow: [
              BoxShadow(
                color: ProfilePalette.forestGreen.withValues(alpha: 0.04),
                blurRadius: 8,
                offset: const Offset(0, 3),
              ),
            ],
          ),
          child: LayoutBuilder(
            builder: (context, constraints) {
              final stackBadge = trailingBadge != null &&
                  trailingBadge!.isNotEmpty &&
                  (constraints.maxWidth < 280 ||
                      MediaQuery.textScalerOf(context).scale(14) > 20);
              final badgeWidget =
                  (trailingBadge != null && trailingBadge!.isNotEmpty)
                      ? Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 10,
                            vertical: 4,
                          ),
                          decoration: BoxDecoration(
                            color: ProfilePalette.mintAccent,
                            borderRadius: BorderRadius.circular(12),
                          ),
                          child: Text(
                            trailingBadge!,
                            style: const TextStyle(
                              fontSize: 12,
                              fontWeight: FontWeight.w700,
                              color: ProfilePalette.forestGreen,
                            ),
                          ),
                        )
                      : null;

              return Row(
                children: [
                  Container(
                    width: 42,
                    height: 42,
                    decoration: BoxDecoration(
                      color: ProfilePalette.mintAccent,
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child:
                        Icon(icon, color: ProfilePalette.leafGreen, size: 22),
                  ),
                  const SizedBox(width: 14),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(
                          title,
                          style: const TextStyle(
                            fontSize: 15.5,
                            fontWeight: FontWeight.w700,
                            color: ProfilePalette.inkPrimary,
                          ),
                        ),
                        const SizedBox(height: 2),
                        Text(
                          subtitle,
                          style: const TextStyle(
                            fontSize: 12.5,
                            color: ProfilePalette.inkSecondary,
                          ),
                        ),
                        if (stackBadge) ...[
                          const SizedBox(height: 6),
                          badgeWidget!,
                        ],
                      ],
                    ),
                  ),
                  if (!stackBadge && badgeWidget != null) ...[
                    const SizedBox(width: 8),
                    badgeWidget,
                  ],
                  const SizedBox(width: 6),
                  const Icon(
                    Icons.chevron_right_rounded,
                    color: ProfilePalette.inkSecondary,
                    size: 22,
                  ),
                ],
              );
            },
          ),
        ),
      ),
    );
  }
}
