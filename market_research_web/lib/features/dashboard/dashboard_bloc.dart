import 'package:flutter_bloc/flutter_bloc.dart';
import '../../research_bloc.dart';

enum Section {
  overview,
  applications,
  intakes,
  districts,
  courses,
  interests,
  campus,
  contacts,
  reports,
  settings,
  administrators;

  bool get usesSummary => switch (this) {
        applications || intakes || contacts || settings || administrators => false,
        _ => true,
      };
}

enum Destination { account, registration, pdf, xlsx, drawer }

sealed class DashboardEvent {
  const DashboardEvent();
}

class DashboardOpened extends DashboardEvent {
  const DashboardOpened();
}

class SurveyOpened extends DashboardEvent {
  const SurveyOpened();
}

class SidebarToggled extends DashboardEvent {
  const SidebarToggled();
}

class SectionSelected extends DashboardEvent {
  const SectionSelected(this.section);
  final Section section;
}

class RefreshRequested extends DashboardEvent {
  const RefreshRequested();
}

class FiltersChanged extends DashboardEvent {
  const FiltersChanged(this.filters);
  final Map<String, String> filters;
}

class NavigationRequested extends DashboardEvent {
  const NavigationRequested(this.destination);
  final Destination destination;
}

class DashboardState {
  const DashboardState(
      {this.admin = false,
      this.section = Section.overview,
      this.collapsed = false,
      this.loading = false,
      this.filters = const {},
      this.summary,
      this.error,
      this.refreshId = 0,
      this.destination});
  final bool admin, collapsed, loading;
  final Section section;
  final Map<String, String> filters;
  final Map<String, dynamic>? summary;
  final String? error;
  final int refreshId;
  final Destination? destination;

  bool get canManageAdmins => summary?['can_manage_admins'] == true;
  String get filterQuery => filters.isEmpty ? '' : '?${Uri(queryParameters: filters).query}';

  DashboardState copy(
          {Section? section,
          bool? collapsed,
          bool? loading,
          Map<String, String>? filters,
          Map<String, dynamic>? summary,
          String? error,
          bool reset = false,
          int? refreshId,
          Destination? destination}) =>
      DashboardState(
          admin: admin,
          section: section ?? this.section,
          collapsed: collapsed ?? this.collapsed,
          loading: loading ?? this.loading,
          filters: filters ?? this.filters,
          refreshId: refreshId ?? this.refreshId,
          summary: reset ? null : summary ?? this.summary,
          error: reset ? error : error ?? this.error,
          destination: destination);
}

class DashboardBloc extends Bloc<DashboardEvent, DashboardState> {
  DashboardBloc(this.repo) : super(const DashboardState()) {
    on<DashboardOpened>((_, emit) async {
      if (state.admin) return;
      emit(DashboardState(admin: true, collapsed: state.collapsed));
      await _summary(emit);
    });
    on<SurveyOpened>((_, emit) {
      ++_generation;
      emit(DashboardState(collapsed: state.collapsed));
    });
    on<SidebarToggled>((_, emit) => emit(state.copy(collapsed: !state.collapsed)));
    on<NavigationRequested>((event, emit) {
      if (!state.admin && event.destination != Destination.registration) return;
      emit(state.copy(destination: event.destination));
    });
    on<SectionSelected>((event, emit) {
      if (event.section == Section.administrators && !state.canManageAdmins) return;
      if (state.admin) emit(state.copy(section: event.section));
    });
    on<FiltersChanged>((event, emit) async {
      if (!state.admin || !state.section.usesSummary) return;
      emit(state.copy(filters: Map.unmodifiable(event.filters), reset: true));
      await _summary(emit);
    });
    on<RefreshRequested>((_, emit) async {
      if (!state.admin || state.loading) return;
      // Mounted feature blocs own their filters, pagination and private records.
      // A refresh never navigates, repeats a write, or starts an export.
      emit(state.copy(refreshId: state.refreshId + 1));
      if (state.section.usesSummary || state.summary == null) await _summary(emit);
    });
  }
  final ResearchRepository repo;
  int _generation = 0;
  Future<void> _summary(Emitter<DashboardState> emit) async {
    final generation = ++_generation;
    emit(state.copy(loading: true, reset: state.error != null));
    try {
      final data = await repo.get('summary${state.filterQuery}');
      if (!emit.isDone && generation == _generation)
        emit(state.copy(loading: false, summary: data));
    } catch (e) {
      if (emit.isDone || generation != _generation) return;
      final denied = e is ResearchFailure && (e.status == 401 || e.status == 403);
      emit(state.copy(
          loading: false,
          reset: true,
          error: denied
              ? 'Open Account / sign out and sign in as an administrator.'
              : 'Dashboard unavailable. Check your connection and try again.'));
    }
  }
}
