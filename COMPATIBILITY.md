# AniList compatibility

This service implements a read-only anime subset. Compare your query with the [deployed schema](schema.graphql) before changing the endpoint. See the [integration guide](README.md) for examples.

The inventory below uses the [published AniList reference at revision 03281c0](https://github.com/AniList/docs/tree/03281c0a4bbf0c7f2097e0c935cddaed1096aa65/docs/reference). It covers root queries, mutations, paginated collections, media fields and discovery arguments. The published reference can lag the live schema. A matching field name does not guarantee identical types, availability, pagination or rankings.

## How to read the results

| Area | Behavior here |
| --- | --- |
| Public anime discovery | Use one aliased Page per section. The catalog determines ranks. Trending rank and measured activity are separate. |
| Schedules | The calendar supports all published arguments. Negative event IDs are local. Searches operate within the requested or default window. |
| Media trends | Snapshots only. An episode-specific trend or inProgress count is unavailable. Historical results depend on the current instance. |
| Field coverage | Cards, related media and calendar entries contain fewer fields than full profiles. Extra fields can be null or empty. |
| Additional fields | Media.simkl and Media.seasons are local extensions. Remove them before sending a query to another GraphQL service. |
| Accounts | The service has no user sessions or AniList tokens. Personal lists, social activity and mutations are unavailable. |

## Query

5 of 27 published names appear in this schema.

**Available**

`AiringSchedule`, `GenreCollection`, `Media`, `MediaTrend`, `Page`

**Unavailable**

`Activity`, `ActivityReply`, `AniChartUser`, `Character`, `ExternalLinkSourceCollection`, `Follower`, `Following`, `Like`, `Markdown`, `MediaList`, `MediaListCollection`, `MediaTagCollection`, `Notification`, `Recommendation`, `Review`, `SiteStatistics`, `Staff`, `Studio`, `Thread`, `ThreadComment`, `User`, `Viewer`

## Page

4 of 19 published names appear in this schema.

**Available**

`airingSchedules`, `media`, `mediaTrends`, `pageInfo`

**Unavailable**

`activities`, `activityReplies`, `characters`, `followers`, `following`, `likes`, `mediaList`, `notifications`, `recommendations`, `reviews`, `staff`, `studios`, `threadComments`, `threads`, `users`

## Media fields

40 of 55 published names appear in this schema.

**Available**

`airingSchedule`, `averageScore`, `bannerImage`, `characters`, `countryOfOrigin`, `coverImage`, `description`, `duration`, `endDate`, `episodes`, `externalLinks`, `favourites`, `format`, `genres`, `hashtag`, `id`, `idMal`, `isAdult`, `isLicensed`, `meanScore`, `nextAiringEpisode`, `popularity`, `rankings`, `recommendations`, `relations`, `season`, `seasonYear`, `siteUrl`, `source`, `staff`, `startDate`, `status`, `studios`, `synonyms`, `tags`, `title`, `trailer`, `trending`, `trends`, `type`

**Unavailable**

`autoCreateForumThread`, `chapters`, `isFavourite`, `isFavouriteBlocked`, `isLocked`, `isRecommendationBlocked`, `isReviewBlocked`, `mediaListEntry`, `modNotes`, `reviews`, `seasonInt`, `stats`, `streamingEpisodes`, `updatedAt`, `volumes`

**Local additions**

`seasons`, `simkl`

## Media arguments

34 of 71 published names appear in this schema.

**Available**

`averageScore`, `averageScore_greater`, `averageScore_lesser`, `averageScore_not`, `countryOfOrigin`, `countryOfOrigin_in`, `countryOfOrigin_not_in`, `episodes`, `episodes_greater`, `episodes_lesser`, `format`, `format_in`, `format_not`, `format_not_in`, `genre`, `genre_in`, `genre_not_in`, `id`, `id_not`, `id_not_in`, `isAdult`, `popularity`, `popularity_greater`, `popularity_lesser`, `popularity_not`, `search`, `season`, `seasonYear`, `sort`, `status`, `status_in`, `status_not`, `status_not_in`, `type`

**Unavailable**

`chapters`, `chapters_greater`, `chapters_lesser`, `duration`, `duration_greater`, `duration_lesser`, `endDate`, `endDate_greater`, `endDate_lesser`, `endDate_like`, `idMal`, `idMal_in`, `idMal_not`, `idMal_not_in`, `id_in`, `isLicensed`, `licensedBy`, `licensedById`, `licensedById_in`, `licensedBy_in`, `minimumTagRank`, `onList`, `source`, `source_in`, `startDate`, `startDate_greater`, `startDate_lesser`, `startDate_like`, `tag`, `tagCategory`, `tagCategory_in`, `tagCategory_not_in`, `tag_in`, `tag_not_in`, `volumes`, `volumes_greater`, `volumes_lesser`

## AiringSchedule arguments

19 of 19 published names appear in this schema.

**Available**

`airingAt`, `airingAt_greater`, `airingAt_lesser`, `episode`, `episode_greater`, `episode_in`, `episode_lesser`, `episode_not`, `episode_not_in`, `id`, `id_in`, `id_not`, `id_not_in`, `mediaId`, `mediaId_in`, `mediaId_not`, `mediaId_not_in`, `notYetAired`, `sort`

## MediaTrend arguments

25 of 25 published names appear in this schema.

**Available**

`averageScore`, `averageScore_greater`, `averageScore_lesser`, `averageScore_not`, `date`, `date_greater`, `date_lesser`, `episode`, `episode_greater`, `episode_lesser`, `episode_not`, `mediaId`, `mediaId_in`, `mediaId_not`, `mediaId_not_in`, `popularity`, `popularity_greater`, `popularity_lesser`, `popularity_not`, `releasing`, `sort`, `trending`, `trending_greater`, `trending_lesser`, `trending_not`

## MediaSort values

33 of 37 published names appear in this schema.

**Available**

`DURATION`, `DURATION_DESC`, `END_DATE`, `END_DATE_DESC`, `EPISODES`, `EPISODES_DESC`, `FAVOURITES`, `FAVOURITES_DESC`, `FORMAT`, `FORMAT_DESC`, `ID`, `ID_DESC`, `POPULARITY`, `POPULARITY_DESC`, `SCORE`, `SCORE_DESC`, `SEARCH_MATCH`, `START_DATE`, `START_DATE_DESC`, `STATUS`, `STATUS_DESC`, `TITLE_ENGLISH`, `TITLE_ENGLISH_DESC`, `TITLE_NATIVE`, `TITLE_NATIVE_DESC`, `TITLE_ROMAJI`, `TITLE_ROMAJI_DESC`, `TRENDING`, `TRENDING_DESC`, `TYPE`, `TYPE_DESC`, `UPDATED_AT`, `UPDATED_AT_DESC`

**Unavailable**

`CHAPTERS`, `CHAPTERS_DESC`, `VOLUMES`, `VOLUMES_DESC`

## Mutations

All published mutations are unavailable.

`DeleteActivity`, `DeleteActivityReply`, `DeleteCustomList`, `DeleteMediaListEntry`, `DeleteReview`, `DeleteThread`, `DeleteThreadComment`, `RateReview`, `SaveActivityReply`, `SaveListActivity`, `SaveMediaListEntry`, `SaveMessageActivity`, `SaveRecommendation`, `SaveReview`, `SaveTextActivity`, `SaveThread`, `SaveThreadComment`, `ToggleActivityPin`, `ToggleActivitySubscription`, `ToggleFavourite`, `ToggleFollow`, `ToggleLike`, `ToggleLikeV2`, `ToggleThreadSubscription`, `UpdateAniChartHighlights`, `UpdateAniChartSettings`, `UpdateFavouriteOrder`, `UpdateMediaListEntries`, `UpdateUser`
