import React, { useEffect, useState } from 'react';
import { NavLink } from 'react-router-dom';

import { ROUTES } from 'router/const';

import {
    StyledBrand,
    StyledHeader,
    StyledNav,
    StyledNavLink,
    StyledSubtitle,
    StyledTitle,
} from './units';

export const Header: React.FC = () => {
    const [health, setHealth] = useState('…');

    useEffect(() => {
        fetch('/health')
            .then((res) => (res.ok ? res.json() : Promise.reject()))
            .then((data: { status?: string }) => setHealth(data.status ?? 'ok'))
            .catch(() => setHealth('недоступен'));
    }, []);

    return (
        <StyledHeader>
            <StyledBrand>
                <span className="brand-mark" aria-hidden="true">
                    A
                </span>
                <div>
                    <StyledTitle>ArchDiscovery</StyledTitle>
                    <StyledSubtitle>Архитектура из кода GitHub/GitLab · JSON-отчёт</StyledSubtitle>
                </div>
            </StyledBrand>
            <StyledNav>
                <StyledNavLink to={ROUTES.projects} end>
                    Проекты
                </StyledNavLink>
                <StyledNavLink to={ROUTES.tasks}>Задачи</StyledNavLink>
            </StyledNav>
            <span className="health">{`API: ${health}`}</span>
        </StyledHeader>
    );
};
