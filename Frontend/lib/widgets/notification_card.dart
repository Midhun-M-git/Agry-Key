import 'package:flutter/material.dart';
import '../models/notification.dart';

class NotificationCard extends StatelessWidget {
  final AppNotification notification;
  final VoidCallback? onTap;
  final VoidCallback? onDismiss;

  const NotificationCard({
    super.key,
    required this.notification,
    this.onTap,
    this.onDismiss,
  });

  IconData _getIconForType(String type) {
    switch (type.toUpperCase()) {
      case 'WEATHER':
        return Icons.cloud_outlined;
      case 'MARKET':
        return Icons.trending_up;
      case 'SCHEME':
        return Icons.account_balance_outlined;
      case 'DISEASE':
        return Icons.healing_outlined;
      case 'ORDER':
        return Icons.shopping_bag_outlined;
      case 'ALERT':
      default:
        return Icons.notifications_active_outlined;
    }
  }

  Color _getColorForType(String type) {
    switch (type.toUpperCase()) {
      case 'WEATHER':
        return Colors.blue;
      case 'MARKET':
        return Colors.green;
      case 'SCHEME':
        return Colors.purple;
      case 'DISEASE':
        return Colors.red;
      case 'ORDER':
        return Colors.teal;
      case 'ALERT':
      default:
        return Colors.amber.shade800;
    }
  }

  @override
  Widget build(BuildContext context) {
    final typeColor = _getColorForType(notification.alertType);

    return Dismissible(
      key: Key('notif_${notification.id}'),
      onDismissed: (_) => onDismiss?.call(),
      background: Container(
        color: Colors.red.shade400,
        alignment: Alignment.centerRight,
        padding: const EdgeInsets.only(right: 20),
        child: const Icon(Icons.delete, color: Colors.white),
      ),
      child: Container(
        margin: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
        decoration: BoxDecoration(
          color: notification.isRead ? Colors.white : Colors.green.shade50.withOpacity(0.5),
          borderRadius: BorderRadius.circular(14),
          border: Border.all(
            color: notification.isRead ? Colors.grey.shade200 : Colors.green.shade200,
          ),
          boxShadow: [
            BoxShadow(
              color: Colors.black.withOpacity(0.03),
              blurRadius: 4,
              offset: const Offset(0, 2),
            ),
          ],
        ),
        child: Material(
          color: Colors.transparent,
          borderRadius: BorderRadius.circular(14),
          clipBehavior: Clip.antiAlias,
          child: ListTile(
            onTap: onTap,
            leading: CircleAvatar(
              backgroundColor: typeColor.withOpacity(0.12),
              child: Icon(_getIconForType(notification.alertType), color: typeColor, size: 22),
            ),
            title: Text(
              notification.title,
              style: TextStyle(
                fontSize: 15,
                fontWeight: notification.isRead ? FontWeight.w500 : FontWeight.bold,
              ),
            ),
            subtitle: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const SizedBox(height: 4),
                Text(
                  notification.message,
                  style: TextStyle(
                    fontSize: 13,
                    color: Colors.grey.shade700,
                  ),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
                const SizedBox(height: 6),
                Row(
                  children: [
                    Container(
                      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                      decoration: BoxDecoration(
                        color: Colors.grey.shade100,
                        borderRadius: BorderRadius.circular(4),
                        border: Border.all(color: Colors.grey.shade300),
                      ),
                      child: Text(
                        _getSource(notification),
                        style: TextStyle(fontSize: 10, color: Colors.grey.shade700, fontWeight: FontWeight.w500),
                      ),
                    ),
                    if (notification.createdAt != null) ...[
                      const SizedBox(width: 8),
                      Text(
                        _formatDateTime(notification.createdAt!),
                        style: TextStyle(fontSize: 10, color: Colors.grey.shade600),
                      ),
                    ],
                  ],
                ),
              ],
            ),
            trailing: !notification.isRead
                ? Container(
                    padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 3),
                    decoration: BoxDecoration(
                      color: Colors.green.shade600,
                      borderRadius: BorderRadius.circular(6),
                    ),
                    child: const Text(
                      "NEW",
                      style: TextStyle(color: Colors.white, fontSize: 9, fontWeight: FontWeight.bold),
                    ),
                  )
                : null,
          ),
        ),
      ),
    );
  }

  String _getSource(AppNotification n) {
    final metaSource = n.metadata?['source'] ?? n.metadata?['source_reference'];
    if (metaSource != null && metaSource.toString().isNotEmpty) {
      return metaSource.toString();
    }
    switch (n.alertType.toUpperCase()) {
      case 'WEATHER':
        return 'Open-Meteo';
      case 'ORDER':
        return 'Order Event';
      case 'MARKET':
        return 'Agmarknet';
      case 'SCHEME':
        return 'Govt Scheme';
      case 'DISEASE':
        return 'Agri-Advisory';
      default:
        return 'Agry-Key System';
    }
  }

  String _formatDateTime(DateTime dt) {
    final day = dt.day.toString().padLeft(2, '0');
    final mon = dt.month.toString().padLeft(2, '0');
    final yr = dt.year;
    final hr = dt.hour.toString().padLeft(2, '0');
    final min = dt.minute.toString().padLeft(2, '0');
    return '$day/$mon/$yr $hr:$min';
  }

}
