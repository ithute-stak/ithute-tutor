import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import '../../features/dashboard/dashboard_bloc.dart';
import '../../shared/widgets/tutor_brand.dart';
import '../theme/ithute_theme.dart';
import 'admin_sidebar.dart';

class PortalBar extends StatelessWidget implements PreferredSizeWidget {
  const PortalBar({super.key, required this.state});
  final DashboardState state;
  @override
  Size get preferredSize => Size.fromHeight(state.admin ? 64 : kToolbarHeight);

  @override
  Widget build(BuildContext context) {
    final bloc = context.read<DashboardBloc>();
    final width = MediaQuery.sizeOf(context).width;
    final wide = width >= desktopWidth;
    final iconsOnly = width < 760 || MediaQuery.textScalerOf(context).scale(14) > 18;
    Widget action(String label, IconData icon, DashboardEvent event,
        {bool busy = false, bool filled = false}) {
      final callback = busy ? null : () => bloc.add(event);
      final symbol = busy
          ? const SizedBox.square(
              dimension: 18,
              child: CircularProgressIndicator(color: Colors.white, strokeWidth: 2))
          : Icon(icon, size: 20);
      if (iconsOnly) return IconButton(tooltip: label, onPressed: callback, icon: symbol);
      return TextButton.icon(
          style: TextButton.styleFrom(
              foregroundColor: Colors.white,
              disabledForegroundColor: Colors.white70,
              backgroundColor: filled ? Colors.white12 : null,
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 15)),
          onPressed: callback,
          icon: symbol,
          label: Text(label));
    }

    return AppBar(
      toolbarHeight: preferredSize.height,
      automaticallyImplyLeading: false,
      leading: state.admin
          ? IconButton(
              tooltip: !wide
                  ? 'Open navigation'
                  : state.collapsed
                      ? 'Expand sidebar'
                      : 'Collapse sidebar',
              icon: Icon(!wide
                  ? Icons.menu_rounded
                  : state.collapsed
                      ? Icons.menu_open_rounded
                      : Icons.menu_rounded),
              onPressed: () => bloc.add(
                  wide ? const SidebarToggled() : const NavigationRequested(Destination.drawer)),
            )
          : null,
      titleSpacing: state.admin ? 4 : 16,
      title: const TutorBrand(),
      flexibleSpace: const DecoratedBox(
          decoration: BoxDecoration(gradient: LinearGradient(colors: [ink, Color(0xff12665e)]))),
      actions: state.admin
          ? [
              action('Refresh', Icons.refresh_rounded, const RefreshRequested(),
                  busy: state.loading),
              if (!iconsOnly)
                const VerticalDivider(
                    indent: 21, endIndent: 21, color: Colors.white30, width: 16),
              action('Account / sign out', Icons.manage_accounts_outlined,
                  const NavigationRequested(Destination.account)),
              if (!iconsOnly) const SizedBox(width: 10),
              action('Survey', Icons.arrow_back_rounded, const SurveyOpened(), filled: true),
              SizedBox(width: iconsOnly ? 4 : 18),
            ]
          : [
              TextButton(
                  onPressed: () => bloc.add(const NavigationRequested(Destination.registration)),
                  child: const Text('Apply', style: TextStyle(color: Colors.white))),
              TextButton.icon(
                  style: TextButton.styleFrom(
                      foregroundColor: Colors.white, backgroundColor: Colors.white12),
                  onPressed: () => bloc.add(const DashboardOpened()),
                  icon: const Icon(Icons.lock_outline, size: 18),
                  label: const Text('Admin')),
              const SizedBox(width: 8),
            ],
    );
  }
}
