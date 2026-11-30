        // Album Info Sichtbarkeit (Taste H)
        function toggleInfoVisibility(hide) {
            if (hide) {
                document.body.classList.add('hide-info');
                localStorage.setItem('hideAlbumInfo', 'true');
            } else {
                document.body.classList.remove('hide-info');
                localStorage.removeItem('hideAlbumInfo');
            }
        }

        document.addEventListener('keydown', function(e) {
            if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA' || e.target.isContentEditable) {
                return;
            }
            if (e.key === 'h' || e.key === 'H') {
                const isHidden = document.body.classList.contains('hide-info');
                toggleInfoVisibility(!isHidden);
            }
        });

        if (localStorage.getItem('hideAlbumInfo') === 'true') {
            document.body.classList.add('hide-info');
        }

        window.onscroll = function() {
            var btn = document.querySelector(".scroll-top-btn");
            if (document.body.scrollTop > 300 || document.documentElement.scrollTop > 300) {
                btn.style.display = "flex";
            } else {
                btn.style.display = "none";
            }
        };

        function clearSearch() {
            var input = document.getElementById("myInput");
            input.value = "";
            searchPosters();
        }

        function searchPosters() {
            updateVisibility();
        }

        function toggleFilter(type, btn) {
            btn.classList.toggle("active");
            updateVisibility();
        }

        function updateVisibility() {  
            var input = document.getElementById("myInput");
            var clearIcon = document.querySelector(".clear-icon");
            var filterText = input.value.toLowerCase();
            
            if (filterText.length > 0) {
                clearIcon.style.display = "block";
            } else {  
                clearIcon.style.display = "none";
            }

            var btnTino = document.querySelector(".filter-button[data-filter='tino']");
            var btnWire = document.querySelector(".filter-button[data-filter='wire']");
            var filterTino = btnTino ? btnTino.classList.contains("active") : false;
            var filterWire = btnWire ? btnWire.classList.contains("active") : false;

            var posters = document.getElementsByClassName("album-poster");
            for (var i = 0; i < posters.length; i++) {  
                var p = posters[i];
                var searchData = p.getAttribute("data-search") || "";
                var isTino = (p.getAttribute("data-tino") === '1');
                var isWire = (p.getAttribute("data-wire") === '1');

                var visible = searchData.includes(filterText);
                
                if (filterTino && !isTino) visible = false;
                if (filterWire && !isWire) visible = false;

                p.style.display = visible ? "" : "none";
            }
        }

        function toggleMenu(menuId, btnId) {
            var menu = document.getElementById(menuId || "menuContent");
            var btn = document.getElementById(btnId) || document.querySelector(".hamburger-btn");
            if (menu) menu.classList.toggle("show");
            if (btn) btn.classList.toggle("active");
        }

        window.addEventListener('click', function(e) {
            const menus = ["menuContent", "menuContentFooter"];
            const btns = ["hamburgerBtn", "hamburgerBtnFooter"];
            
            for (let i = 0; i < menus.length; i++) {
                var menu = document.getElementById(menus[i]);
                var btn = document.getElementById(btns[i]);
                if (menu && btn && !menu.contains(e.target) && !btn.contains(e.target)) {
                    menu.classList.remove("show");
                    btn.classList.remove("active");
                }
            }
        });

        let currentSort = { criteria: '__SORT_CRITERIA__', direction: __SORT_DIRECTION__ };

        function sortPosters(criteria, btn) {
            var wall = document.querySelector(".poster-wall");
            var posters = Array.from(wall.querySelectorAll(".album-poster"));
            if (currentSort.criteria === criteria) {
                currentSort.direction *= -1;
            } else {
                currentSort.criteria = criteria;
                currentSort.direction = (criteria === 'rating' || criteria === 'added'  || criteria === 'played' || criteria === 'year') ? -1 : 1;
            }
            document.querySelectorAll(".sort-button").forEach(b => {
                b.classList.remove("active");
                b.innerHTML = b.innerHTML.replace(/ [↑↓]$/, "");
            });
            if (btn) {
                btn.classList.add("active");
                btn.innerHTML += (currentSort.direction === 1 ? " ↑" : " ↓");
            }
            posters.sort((a, b) => {
                var valA = a.getAttribute("data-" + criteria) || "";
                var valB = b.getAttribute("data-" + criteria) || "";
                if (criteria === 'rating' || criteria === 'year') {
                    var cmp = parseInt(valA || "0") - parseInt(valB || "0");
                    if (cmp !== 0) {
                        return cmp * currentSort.direction;
                    } else {
                        var artistA = a.getAttribute("data-artist") || "";
                        var artistB = b.getAttribute("data-artist") || "";
                        var artistCmp = artistA.localeCompare(artistB, 'de', {sensitivity: 'base'});
                        if (artistCmp !== 0) return artistCmp;
                        var albumA = a.getAttribute("data-album") || "";
                        var albumB = b.getAttribute("data-album") || "";
                        return albumA.localeCompare(albumB, 'de', {sensitivity: 'base'});
                    }
                } else {
                    var cmp = valA.localeCompare(valB, 'de', {sensitivity: 'base'});
                    return cmp * currentSort.direction;
                }
            });
            posters.forEach(poster => wall.appendChild(poster));
        }

        window.addEventListener('DOMContentLoaded', () => {
            if (currentSort.criteria) {
                const buttons = document.querySelectorAll(".sort-button");
                for (let btn of buttons) {
                    if (btn.getAttribute("onclick").includes("'" + currentSort.criteria + "'")) {
                        btn.classList.add("active");
                        btn.innerHTML += (currentSort.direction === 1 ? " ↑" : " ↓");
                        break;
                    }
                }
            }

            const wall = document.querySelector(".poster-wall");
            if (wall) {
                wall.addEventListener('click', function(e) {
                    const poster = e.target.closest('.album-poster');
                    if (!poster) return;

                    const closestLink = e.target.closest('a');
                    if (closestLink && closestLink !== poster) {
                        return;
                    }

                    const artist = poster.getAttribute('data-artist') || poster.getAttribute('data-artist-raw');
                    const album = poster.getAttribute('data-album');
                    if (artist && album) {
                        const copyText = artist + " - " + album;
                        navigator.clipboard.writeText(copyText).then(() => {
                            showToast("Kopiert: " + copyText);
                        }).catch(err => {
                            console.error('Fehler beim Kopieren:', err);
                        });
                    }
                });
            }
        });

        function showToast(message) {
            let toast = document.getElementById("copy-toast");
            if (!toast) {
                toast = document.createElement("div");
                toast.id = "copy-toast";
                toast.className = "copy-toast";
                document.body.appendChild(toast);
            }
            toast.textContent = message;
            toast.classList.remove("show");
            void toast.offsetWidth;
            toast.classList.add("show");
            
            if (window.copyToastTimeout) {
                clearTimeout(window.copyToastTimeout);
            }
            window.copyToastTimeout = setTimeout(() => {
                toast.classList.remove("show");
            }, 2000);
        }
