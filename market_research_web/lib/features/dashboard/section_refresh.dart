import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'dashboard_bloc.dart';

/// Bind the app bar only to the current section, without mounting inactive pages.
class SectionRefresh extends StatelessWidget {
  const SectionRefresh(
      {super.key, required this.section, required this.onRefresh, required this.child});
  final Section section;
  final VoidCallback onRefresh;
  final Widget child;
  @override
  Widget build(BuildContext context) {
    final dashboard = context.read<DashboardBloc?>();
    if (dashboard == null) return child;
    return BlocListener<DashboardBloc, DashboardState>(
      bloc: dashboard,
      listenWhen: (previous, next) =>
          next.admin && next.section == section && next.refreshId != previous.refreshId,
      listener: (_, __) => onRefresh(),
      child: child,
    );
  }
}
